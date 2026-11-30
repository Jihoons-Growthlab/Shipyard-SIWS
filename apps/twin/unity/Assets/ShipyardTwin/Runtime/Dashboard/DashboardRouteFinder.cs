using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using UnityEngine;
using UnityEngine.UIElements;

namespace ShipyardTwin
{
    /// <summary>
    /// 길찾기 in the twin. The rail button opens a slim side panel and moves the camera (eased) to a map view of the
    /// whole yard, framed in the free area beside the panel; closing returns to the previous view. On the map the
    /// first click sets the origin, the second the destination and the route is found at once (ERP GET /api/route,
    /// the answer the portal shows). Clicks off the roads move to the nearest walkable road point (with a notice);
    /// a stop shelter or a facility with a road connection is taken as such. Each end can be changed (변경, then a
    /// click) or cleared, the two swapped, everything reset. Drags move the camera and never pick; clicks on panels
    /// and markers never reach the map.
    /// Screen-space markers (<see cref="MapMarkerLayer"/>): origin and destination pins, bus stops with routes, every
    /// shuttle with its route and state; a stop or bus click opens a card (bus: link to the portal 3D detail). Walk or
    /// shuttle mode picks the option (departing now); stops and buses can be hidden. No guided simulation: the route
    /// shows walking figures along walking legs, a bus circle on each ride and tags where to get on, off or change,
    /// and the panel lists the same steps with the same icons.
    /// </summary>
    [RequireComponent(typeof(UIDocument))]
    public sealed class DashboardRouteFinder : MonoBehaviour
    {
        /// <summary>Command line: open the finder and ask the ERP for a route once the yard is built (screenshots).</summary>
        public const string RouteArgument = "-shipyard-route";

        /// <summary>Command line: show a saved ERP route response (GET /api/route body) without asking the ERP.</summary>
        public const string RouteFileArgument = "-shipyard-route-file";

        /// <summary>Command line: open the finder at start (screenshots of the map view and markers).</summary>
        public const string OpenArgument = "-shipyard-route-open";

        /// <summary>Command line (checks): yard points "x,y;x,y" clicked on the map one after the other, then the finder closes.</summary>
        public const string ClicksArgument = "-shipyard-route-clicks";

        private const float ClickSlopPixels = 8f;
        private List<Vector2> _startClicks;
        private float _nextClick;
        private const float SnapNoticeMetres = 4f, SnapLimitMetres = 400f;
        private static readonly string[] Ends = { "from", "to" };

        private VisualElement _root, _panel, _options, _steps, _card;
        private Button _nav;
        private Label _status, _summary;
        private ScrollView _scroll;
        private MapMarkerLayer _markers;
        private readonly Dictionary<string, TextField> _fields = new Dictionary<string, TextField>();
        private readonly Dictionary<string, VisualElement> _suggest = new Dictionary<string, VisualElement>();
        private readonly Dictionary<string, Button> _changeButtons = new Dictionary<string, Button>();
        private readonly Dictionary<string, RoutePoint> _ends = new Dictionary<string, RoutePoint>();
        private readonly Dictionary<string, Button> _modeButtons = new Dictionary<string, Button>();
        private Button _stopsToggle, _busesToggle;
        private string _armed, _mode = "shuttle", _notice, _cardKind, _cardId;
        private RouteResult _result;
        private int _option;
        private Vector2 _pressAt;
        private bool _pressValid, _closePopup, _focusPlan = true;
        private (Vector3 Pivot, float Yaw, float Pitch, float Distance)? _savedCamera;
        private CancellationTokenSource _request;
        private float _nextLive;
        private string[] _startRoute;
        private string _startFile;
        private bool _startOpen;

        public bool IsOpen => _panel != null && _panel.style.display == DisplayStyle.Flex;

        // ------------------------------------------------------------------ building

        private void Start()
        {
            _root = GetComponent<UIDocument>().rootVisualElement;
            var rail = _root?.Q("rail");
            if (rail == null) return;
            _nav = new Button(() => SetOpen(!IsOpen)) { name = "nav-route", tooltip = "길찾기 (도보·셔틀)" };
            _nav.AddToClassList("tw-nav");
            _nav.Add(Icon("map", "tw-nav-icon"));
            _nav.Add(Text("길찾기", "tw-nav-label"));
            var depth = rail.Q("nav-depth");
            if (depth != null) rail.Insert(rail.IndexOf(depth) + 1, _nav);
            else rail.Add(_nav);
            _markers = new MapMarkerLayer(_root);
            _markers.SetVisible(false);
            _markers.StopClicked += id => ShowCard("stop", id);
            _markers.BusClicked += id => ShowCard("bus", id);
            DashboardShellView.AddControl(_markers.Root);   // a marker under the pointer blocks camera and map picks
            BuildPanel();
            BuildCard();
            DashboardShellView.AddSidePanel(_panel);
            _root.RegisterCallback<GeometryChangedEvent>(_ => Layout());
            SetOpen(false, restoreCamera: false);
            var args = Environment.GetCommandLineArgs();
            var at = Array.IndexOf(args, RouteArgument);
            if (at >= 0 && at + 2 < args.Length) _startRoute = new[] { args[at + 1], args[at + 2] };
            at = Array.IndexOf(args, RouteFileArgument);
            if (at >= 0 && at + 1 < args.Length) _startFile = args[at + 1];
            _startOpen = Array.IndexOf(args, OpenArgument) >= 0;
            at = Array.IndexOf(args, ClicksArgument);
            if (at >= 0 && at + 1 < args.Length)
            {
                _startClicks = args[at + 1].Split(';').Select(p => p.Split(','))
                    .Select(p => new Vector2(float.Parse(p[0], System.Globalization.CultureInfo.InvariantCulture), float.Parse(p[1], System.Globalization.CultureInfo.InvariantCulture))).ToList();
                _startOpen = true;
            }
        }

        /// <summary>Replays the command-line clicks through the same pick as the mouse (2.5 s apart), then closes after 8 s.</summary>
        private void ReplayClicks()
        {
            if (_startClicks == null || !IsOpen || Time.realtimeSinceStartup < _nextClick) return;
            if (_startClicks.Count == 0)
            {
                _startClicks = null;
                _root.schedule.Execute(() => SetOpen(false)).StartingIn(8000);
                return;
            }

            var yard = _startClicks[0];
            _startClicks.RemoveAt(0);
            _nextClick = Time.realtimeSinceStartup + 2.5f;
            var screen = Camera.main.WorldToScreenPoint(ShipCoordinates.YardToUnity(yard.x, yard.y, YardLayout.QuayLevel));
            Debug.Log($"[ShipyardTwin] route click ({yard.x}, {yard.y}) → screen ({screen.x:0}, {screen.y:0}) for {Target}");
            PickAt(screen);
        }

        private void OnDestroy()
        {
            DashboardShellView.RemoveSidePanel(_panel);
            DashboardShellView.RemoveControl(_card);
            if (_markers != null) DashboardShellView.RemoveControl(_markers.Root);
            _request?.Cancel();
        }

        private static DashboardIcon Icon(string glyph, string cls)
        {
            var icon = new DashboardIcon { Glyph = glyph };
            if (!string.IsNullOrEmpty(cls)) icon.AddToClassList(cls);
            return icon;
        }

        private static Label Text(string text, string cls, VisualElement parent = null)
        {
            var label = new Label(text);
            if (!string.IsNullOrEmpty(cls)) label.AddToClassList(cls);
            label.style.unityTextAlign = TextAnchor.UpperLeft;
            label.style.whiteSpace = WhiteSpace.Normal;
            parent?.Add(label);
            return label;
        }

        private static VisualElement Row(VisualElement parent, float top = 6)
        {
            var row = new VisualElement();
            row.style.flexDirection = FlexDirection.Row;
            row.style.alignItems = Align.Center;
            row.style.marginTop = top;
            parent.Add(row);
            return row;
        }

        private static Button Small(string text, Action click, VisualElement parent, bool grow = false)
        {
            var b = new Button(click) { text = text };
            b.AddToClassList("tw-secondary");
            b.style.marginLeft = b.style.marginRight = 2;
            b.style.paddingLeft = b.style.paddingRight = 6;
            if (grow) b.style.flexGrow = 1;
            parent.Add(b);
            return b;
        }

        private static void Round(VisualElement e, float r)
        {
            var s = e.style;
            s.borderTopLeftRadius = s.borderTopRightRadius = s.borderBottomLeftRadius = s.borderBottomRightRadius = r;
        }

        private void BuildPanel()
        {
            _panel = new VisualElement { name = "route-panel" };
            _panel.AddToClassList("gl-panel");
            var s = _panel.style;
            s.position = Position.Absolute;
            s.paddingLeft = s.paddingRight = 12;
            s.paddingTop = s.paddingBottom = 10;
            s.flexDirection = FlexDirection.Column;

            var header = new VisualElement();
            header.AddToClassList("tw-drawer-header");
            Text("길찾기", "gl-title", header).AddToClassList("tw-drawer-title");
            var close = new Button(() => SetOpen(false)) { tooltip = "길찾기 닫기 (이전 시점으로)" };
            close.AddToClassList("tw-icon-button");
            close.Add(Icon("close", "tw-icon-sm"));
            header.Add(close);
            _panel.Add(header);

            // Travel mode as icons: a walker (walking only) or a walker and a bus (walking + shuttle). Choosing one shows
            // that route at once, and asks for it when both ends are set but nothing has been found yet.
            var modes = Row(_panel, 4);
            foreach (var (key, tip) in new[] { ("walk", "도보"), ("shuttle", "버스 + 도보") })
            {
                var mode = key;
                var chip = Small(string.Empty, () => ChooseMode(mode), modes, grow: true);
                chip.tooltip = tip;
                chip.style.flexDirection = FlexDirection.Row;
                chip.style.justifyContent = Justify.Center;
                chip.style.alignItems = Align.Center;
                chip.style.height = 34;
                var ink = new Color(.9f, .94f, .98f);
                var walker = Icon("walk", null);
                walker.style.width = walker.style.height = 18;
                walker.style.color = ink;
                chip.Add(walker);
                if (key == "shuttle")
                {
                    var plus = Text("+", null, chip);
                    plus.style.color = ink;
                    plus.style.marginLeft = plus.style.marginRight = 3;
                    plus.style.unityFontStyleAndWeight = FontStyle.Bold;
                    chip.Add(MapMarkerLayer.BusPictogram(18, ink, new Color(.08f, .12f, .18f)));
                }

                _modeButtons[key] = chip;
            }

            foreach (var end in Ends)
            {
                var row = new VisualElement();
                row.AddToClassList("tw-search-box");
                row.style.marginTop = 6;
                row.style.marginBottom = 0;
                var pin = Text(end == "from" ? "출발" : "도착", null, row);
                pin.style.color = Color.white;
                pin.style.backgroundColor = end == "from" ? MapMarkerLayer.Origin : MapMarkerLayer.Destination;
                Round(pin, 6);
                pin.style.paddingLeft = pin.style.paddingRight = 6;
                pin.style.fontSize = 11;
                pin.style.unityFontStyleAndWeight = FontStyle.Bold;
                var field = new TextField { name = "route-" + end, maxLength = 60 };
                field.AddToClassList("tw-search-field");
                field.isDelayed = false;
                var which = end;
                field.RegisterValueChangedCallback(evt =>
                {
                    var typed = HangulComposer.Apply(field, evt.newValue);   // WebGL sends loose jamo (ㅇㅏㄴ)
                    if (_ends.TryGetValue(which, out var chosen) && chosen != null && typed == chosen.name) return;
                    Suggest(which, typed);
                });
                field.RegisterCallback<KeyDownEvent>(evt => OnFieldKey(which, evt), TrickleDown.TrickleDown);
                field.RegisterCallback<FocusOutEvent>(_ => _suggest[which].schedule.Execute(() => _suggest[which].style.display = DisplayStyle.None).StartingIn(150));
                row.Add(field);
                var change = new Button(() => Arm(_armed == which ? null : which)) { text = "변경", tooltip = "지도에서 다시 선택" };
                change.AddToClassList("tw-secondary");
                row.Add(change);
                var clear = new Button(() => SetEnd(which, null)) { text = "×", tooltip = "지우기" };
                clear.AddToClassList("tw-secondary");
                row.Add(clear);
                _fields[end] = field;
                _changeButtons[end] = change;
                _panel.Add(row);
                var suggest = new VisualElement();
                suggest.AddToClassList("tw-search-results");
                suggest.style.display = DisplayStyle.None;
                _suggest[end] = suggest;
                _panel.Add(suggest);
            }

            var tools = Row(_panel);
            Small("⇅ 바꾸기", Swap, tools, grow: true);
            Small("↺ 초기화", Reset, tools, grow: true);
            _stopsToggle = Small("정류장", ToggleStops, tools);
            _busesToggle = Small("셔틀", ToggleBuses, tools);

            _status = Text(string.Empty, "tw-search-status", _panel);
            _status.style.display = DisplayStyle.Flex;
            _status.style.marginTop = 8;
            _status.style.fontSize = 13;
            _summary = Text(string.Empty, "tw-search-title", _panel);
            _summary.style.fontSize = 16;
            _summary.style.marginTop = 2;
            _summary.style.display = DisplayStyle.None;

            _scroll = new ScrollView(ScrollViewMode.Vertical);
            _scroll.AddToClassList("tw-scroll");
            _scroll.style.flexShrink = 1;
            _scroll.style.flexGrow = 1;
            _scroll.verticalScrollerVisibility = ScrollerVisibility.Hidden;
            _options = new VisualElement();
            _steps = new VisualElement();
            _scroll.Add(_options);
            _scroll.Add(_steps);
            _panel.Add(_scroll);
            _root.Add(_panel);
            RefreshModes();
            RefreshToggles();
        }

        private void BuildCard()
        {
            _card = new VisualElement { name = "route-card" };
            _card.AddToClassList("gl-panel");
            var s = _card.style;
            s.position = Position.Absolute;
            s.width = 300;
            s.paddingLeft = s.paddingRight = 12;
            s.paddingTop = s.paddingBottom = 10;
            s.display = DisplayStyle.None;
            s.transitionProperty = new List<StylePropertyName> { "opacity", "translate" };
            s.transitionDuration = new List<TimeValue> { new TimeValue(.2f) };
            _root.Add(_card);
            DashboardShellView.AddControl(_card);
        }

        private void Layout()
        {
            if (_panel == null) return;
            var width = _root.layout.width;
            var compact = _root.ClassListContains("tw-compact") || (!float.IsNaN(width) && width < 900f);
            // Design spec (docs/design-system/digital-twin.md): the panel takes the drawer slot right of the rail,
            // the stop/bus card the detail-panel slot on the right (one of the two cards at a time, see ShowCard).
            var s = _panel.style;
            s.left = compact ? 68 : 86;
            s.top = 64;
            s.width = compact ? 300 : 360;
            s.bottom = 16;
            _card.style.right = 16;
            _card.style.top = 64;
        }

        // ------------------------------------------------------------------ open / close and the camera

        public void SetOpen(bool open, bool restoreCamera = true)
        {
            if (_panel == null) return;
            var was = IsOpen;
            _panel.style.display = open ? DisplayStyle.Flex : DisplayStyle.None;
            _nav?.EnableInClassList("tw-nav--active", open);
            _markers?.SetVisible(open);
            _root.EnableInClassList("tw-drawer-open", open);   // the timeline moves right of the drawer slot, as for drawers
            if (!open)
            {
                Arm(null);
                HideCard();
                YardTrafficView.Active?.EndGuide();
                YardSpatialView.Active?.ShowPlan(null, null, false);
                foreach (var f in _fields.Values) f.Blur();
                if (was && restoreCamera && _savedCamera.HasValue)
                {
                    var (pivot, yaw, pitch, distance) = _savedCamera.Value;
                    FindFirstObjectByType<OrbitCameraRig>()?.SetGoals(pivot, yaw, pitch, distance);   // back where the user was
                }

                _savedCamera = null;
                return;
            }

            if (!was)
            {
                GetComponent<DashboardShellView>()?.CollapseSearch();   // one drawer at a time
                var rig = FindFirstObjectByType<OrbitCameraRig>();
                if (rig != null) _savedCamera = (rig.PivotGoal, rig.YawGoal, rig.PitchGoal, rig.DistanceGoal);
                _root.schedule.Execute(MapView).StartingIn(60);   // after the panel narrowed the free area
                RefreshMarkerStops();
            }

            Prompt();
        }

        /// <summary>
        /// The whole yard as a map: looking north at a steep angle over the centre of the roads and stops, at the
        /// distance that fits their extent into the free area beside the panel. The rig eases there.
        /// </summary>
        private void MapView()
        {
            var bounds = YardSpatialView.Active?.YardBounds();
            var rig = FindFirstObjectByType<OrbitCameraRig>();
            var camera = Camera.main;
            if (bounds == null || rig == null || camera == null) return;
            var b = bounds.Value;
            var free = DashboardShellView.FreeArea;
            const float pitch = 62f;
            var tanV = Mathf.Tan(camera.fieldOfView * .5f * Mathf.Deg2Rad);
            var tanH = tanV * camera.aspect;
            var halfWide = b.extents.x * 1.08f;
            var halfDeep = b.extents.z * Mathf.Sin(pitch * Mathf.Deg2Rad) * 1.08f;
            var distance = Mathf.Max(halfWide / (tanH * Mathf.Max(.3f, free.width)), halfDeep / (tanV * Mathf.Max(.3f, free.height)));
            rig.SetGoals(new Vector3(b.center.x, YardLayout.QuayLevel, b.center.z), 0f, pitch, distance);
            YardTrafficView.Active?.SetCameraMode(TrafficCamera.Overview);
        }

        private void SetCamera(TrafficCamera mode)
        {
            if (mode == TrafficCamera.Overview) { MapView(); return; }
            YardTrafficView.Active?.SetCamera(mode);
        }

        // ------------------------------------------------------------------ choosing the ends

        private IEnumerable<SpatialPlace> Places => YardSpatialView.Active?.Source?.Spatial.places ?? Array.Empty<SpatialPlace>();

        /// <summary>Which end the next map click sets: the armed one, else the first that is empty.</summary>
        private string Target => _armed ?? (!_ends.ContainsKey("from") ? "from" : !_ends.ContainsKey("to") ? "to" : null);

        private void Prompt()
        {
            var source = YardSpatialView.Active?.Source;
            if (source == null) { Status("공간 데이터가 없습니다.", true); return; }
            if (!YardSpatialSource.CanRoute) { Status("ERP에 연결되지 않아 경로를 계산할 수 없습니다. 정류장과 셔틀만 표시합니다.", true); return; }
            if (_notice != null) { Status(_notice, true); return; }
            switch (Target)
            {
                case "from": Status("지도에서 출발지를 선택해 주세요.", false); break;
                case "to": Status("지도에서 도착지를 선택해 주세요.", false); break;
                default:
                    if (_result == null) Status("경로를 찾는 중입니다.", false);
                    break;
            }
        }

        private void Status(string text, bool notice)
        {
            _status.text = text;
            _status.EnableInClassList("tw-search-status--notice", notice);
        }

        private void Arm(string which)
        {
            _armed = which;
            foreach (var pair in _changeButtons) pair.Value.EnableInClassList("tw-nav--active", pair.Key == which);
            if (_panel != null && IsOpen) Prompt();
        }

        private void SetEnd(string which, RoutePoint point, string notice = null)
        {
            _notice = notice;
            if (point == null) _ends.Remove(which); else _ends[which] = point;
            _fields[which].SetValueWithoutNotify(point?.name ?? string.Empty);
            _suggest[which].style.display = DisplayStyle.None;
            if (_armed == which) Arm(null);
            _markers.SetEnd(which == "from", point != null ? ShipCoordinates.YardToUnity(point.x, point.y, YardLayout.QuayLevel) : (Vector3?)null);
            ClearRoute();
            if (_ends.ContainsKey("from") && _ends.ContainsKey("to")) Run();
            else Prompt();
        }

        private void ChooseMode(string mode)
        {
            _mode = mode;
            RefreshModes();
            if (_result != null) ShowResult();
            else if (_ends.ContainsKey("from") && _ends.ContainsKey("to")) Run();
        }

        private void ClearRoute()
        {
            _request?.Cancel();
            _result = null;
            YardTrafficView.Active?.EndGuide();
            YardSpatialView.Active?.ShowPlan(null, null, false);
            _options.Clear();
            _steps.Clear();
            _summary.style.display = DisplayStyle.None;
            _markers.RouteStops.Clear();
            _markers.RouteBuses.Clear();
            _markers.SetRouteIcons(Array.Empty<(MapMarkerLayer.RouteIcon, Vector3, string, Color)>());
        }

        private void Swap()
        {
            _ends.TryGetValue("from", out var a);
            _ends.TryGetValue("to", out var b);
            _ends.Remove("from");
            _ends.Remove("to");
            if (b != null) _ends["from"] = b;
            if (a != null) _ends["to"] = a;
            foreach (var end in Ends)
            {
                _ends.TryGetValue(end, out var p);
                _fields[end].SetValueWithoutNotify(p?.name ?? string.Empty);
                _markers.SetEnd(end == "from", p != null ? ShipCoordinates.YardToUnity(p.x, p.y, YardLayout.QuayLevel) : (Vector3?)null);
            }

            ClearRoute();
            if (a != null && b != null) Run(); else Prompt();
        }

        private void Reset()
        {
            _ends.Clear();
            _notice = null;
            foreach (var f in _fields.Values) f.SetValueWithoutNotify(string.Empty);
            _markers.Clear();
            ClearRoute();
            Arm(null);
            HideCard();
            Prompt();
        }

        private void Suggest(string which, string query)
        {
            var box = _suggest[which];
            box.Clear();
            var found = YardSpatial.Search(Places, query);
            foreach (var place in found)
            {
                var card = new Button(() => SetEnd(which, ToPoint(place))) { focusable = true };
                card.AddToClassList("tw-search-card");
                var body = new VisualElement();
                body.AddToClassList("tw-search-body");
                Text(place.Label, "tw-search-title", body);
                Text(place.routable ? (place.category ?? place.kind) + " · " + place.id : "도로 연결 없음 · " + place.id, "tw-search-meta", body);
                card.Add(body);
                box.Add(card);
            }

            box.style.display = found.Count > 0 ? DisplayStyle.Flex : DisplayStyle.None;
        }

        private void OnFieldKey(string which, KeyDownEvent evt)
        {
            if (evt.keyCode == KeyCode.Escape)
            {
                _suggest[which].style.display = DisplayStyle.None;
                evt.StopPropagation();
            }
            else if (evt.keyCode == KeyCode.Return || evt.keyCode == KeyCode.KeypadEnter)
            {
                var first = YardSpatial.Search(Places, _fields[which].value).FirstOrDefault();
                if (first != null) SetEnd(which, ToPoint(first));
                evt.StopPropagation();
            }
        }

        private static RoutePoint ToPoint(SpatialPlace place) => new RoutePoint { @ref = place.@ref, name = place.Label, x = place.x, y = place.y };

        /// <summary>A click on the yard: a stop shelter, a routable facility, or a ground point moved onto the nearest walkable road.</summary>
        private void PickAt(Vector2 screen)
        {
            var which = Target;
            var view = YardSpatialView.Active;
            if (which == null || view == null || Camera.main == null) return;
            var ray = Camera.main.ScreenPointToRay(screen);
            if (Physics.Raycast(ray, out var hit, 6000f) && hit.collider.GetComponentInParent<HoverTarget>() is HoverTarget target && target.Id != null)
            {
                var reference = target.Id.StartsWith(YardSpatialView.StopPrefix, StringComparison.Ordinal) ? "stop:" + target.Id.Substring(YardSpatialView.StopPrefix.Length)
                    : target.Category == TargetCategory.Facility ? "place:" + target.Id : null;
                var place = reference != null ? Places.FirstOrDefault(p => p.@ref == reference && p.routable) : null;
                if (place != null) { SetEnd(which, ToPoint(place)); return; }
            }

            if (!YardSpatialView.TryPick(Camera.main, screen, out var yard, out _)) return;
            if (!view.NearestWalkable(yard, out var road, out var distance) || distance > SnapLimitMetres)
            {
                _notice = "이동 가능한 도로에서 너무 먼 위치입니다. 도로 가까이를 선택해 주세요.";
                Prompt();
                _notice = null;
                return;
            }

            var near = view.Source.Spatial.places.Where(p => p.kind == "시설").OrderBy(p => (new Vector2(p.x, p.y) - road).sqrMagnitude).FirstOrDefault();
            var name = near != null && (new Vector2(near.x, near.y) - road).magnitude < 150f ? near.name + " 부근" : "지도 지점";
            var point = new RoutePoint { @ref = YardSpatial.PointRef(road), name = name, x = road.x, y = road.y };
            SetEnd(which, point, distance > SnapNoticeMetres ? $"선택한 위치를 가장 가까운 도로로 {Mathf.RoundToInt(distance)} m 보정했습니다." : null);
        }

        private void Update()
        {
            if ((_startRoute != null || _startFile != null || _startOpen) && Time.realtimeSinceStartup > 7f) StartFromCommandLine();
            if (!IsOpen) return;
            if (!_root.ClassListContains("tw-drawer-open")) _root.AddToClassList("tw-drawer-open");   // a drawer change elsewhere cleared it
            if (_cardKind != null && ObjectDetailView.Active != null && ObjectDetailView.Active.IsOpen) HideCard();   // a clicked object's popup wins
            if (_startClicks != null && _nextClick == 0f) _nextClick = Time.realtimeSinceStartup + 3f;   // after the map view eased in
            ReplayClicks();
            UpdateLive();
            var traffic = YardTrafficView.Active;
            _markers.SetTraveller(traffic?.TravellerWorld);
            _markers.Update(Camera.main, traffic?.Buses ?? Enumerable.Empty<(string, Vector3, float, VehicleState)>(), BusStyle);
            // Map clicks: a press and release in place, not over a panel or marker, not while guiding.
            if (Input.GetMouseButtonDown(0))
            {
                _pressAt = Input.mousePosition;
                _pressValid = !DashboardShellView.PointerOverUi && traffic?.Guide == null;
            }

            if (Input.GetMouseButton(0) && ((Vector2)Input.mousePosition - _pressAt).magnitude > ClickSlopPixels) _pressValid = false;
            if (Input.GetMouseButtonUp(0) && _pressValid)
            {
                _pressValid = false;
                if (Target != null)
                {
                    PickAt(Input.mousePosition);
                    _closePopup = true;   // the click was a route pick: no object popup for it
                }
            }
        }

        private void LateUpdate()
        {
            if (!_closePopup) return;
            _closePopup = false;
            ObjectDetailView.Active?.Close();
        }

        private (string, Color) BusStyle(string id)
        {
            var vehicle = YardTrafficView.Active?.Vehicle(id);
            var route = YardSpatialView.Active?.Source?.Shuttle.routes.FirstOrDefault(r => r.id == vehicle?.route);
            return ((vehicle?.name ?? id) + (route != null ? " · " + route.id : string.Empty), route?.Colour ?? Color.gray);
        }

        private void RefreshMarkerStops()
        {
            var source = YardSpatialView.Active?.Source;
            if (source == null) return;
            foreach (var stop in source.Shuttle.stops)
            {
                var routes = source.Shuttle.routes.Where(r => r.stops.Contains(stop.id)).Select(r => (r.id, r.Colour));
                _markers.SetStopRoutes(stop.id, stop.name, routes);
                _markers.SetStopWorld(stop.id, ShipCoordinates.YardToUnity(stop.x, stop.y, YardLayout.QuayLevel));
            }
        }

        private void ToggleStops()
        {
            _markers.ShowStops = !_markers.ShowStops;
            YardSpatialView.Active?.SetStopsVisible(_markers.ShowStops);
            RefreshToggles();
        }

        private void ToggleBuses()
        {
            _markers.ShowBuses = !_markers.ShowBuses;
            if (YardTrafficView.Active != null) YardTrafficView.Active.BusesVisible = _markers.ShowBuses;
            RefreshToggles();
        }

        private void RefreshToggles()
        {
            _stopsToggle.text = (_markers.ShowStops ? "✓ " : "") + "정류장";
            _busesToggle.text = (_markers.ShowBuses ? "✓ " : "") + "셔틀";
            _stopsToggle.EnableInClassList("tw-nav--active", _markers.ShowStops);
            _busesToggle.EnableInClassList("tw-nav--active", _markers.ShowBuses);
        }

        private void RefreshModes()
        {
            foreach (var pair in _modeButtons)
            {
                var on = pair.Key == _mode;
                pair.Value.EnableInClassList("tw-nav--active", on);
                // The chosen mode reads at a glance: filled teal with a light edge.
                pair.Value.style.backgroundColor = on ? new Color(.08f, .55f, .52f) : new StyleColor(StyleKeyword.Null);
                var edge = on ? new Color(.45f, .87f, .76f) : new StyleColor(StyleKeyword.Null);
                pair.Value.style.borderTopColor = pair.Value.style.borderBottomColor = pair.Value.style.borderLeftColor = pair.Value.style.borderRightColor = edge;
            }
        }

        // ------------------------------------------------------------------ cards (stop, bus)

        private void HideCard()
        {
            _cardKind = _cardId = null;
            if (_card != null) _card.style.display = DisplayStyle.None;
        }

        private void ShowCard(string kind, string id)
        {
            _cardKind = kind;
            _cardId = id;
            ObjectDetailView.Active?.Close();   // the card uses the detail panel's slot
            _card.style.display = DisplayStyle.Flex;
            _card.style.opacity = 0f;
            _card.style.translate = new Translate(0, 6);
            _card.schedule.Execute(() => { _card.style.opacity = 1f; _card.style.translate = new Translate(0, 0); }).StartingIn(20);
            RenderCard();
        }

        private void RenderCard()
        {
            var source = YardSpatialView.Active?.Source;
            var traffic = YardTrafficView.Active;
            if (_cardKind == null || source == null || traffic == null) return;
            _card.Clear();
            var head = Row(_card, 0);
            var titleBox = new VisualElement();
            titleBox.style.flexGrow = 1;
            head.Add(titleBox);
            var close = new Button(HideCard) { tooltip = "닫기" };
            close.AddToClassList("tw-icon-button");
            close.Add(Icon("close", "tw-icon-sm"));
            head.Add(close);
            void Fact(string key, string value, Color? colour = null)
            {
                var row = Row(_card, 3);
                var k = Text(key, "tw-search-meta", row);
                k.style.minWidth = 80;
                var v = Text(value, "tw-search-sub", row);
                v.style.flexShrink = 1;
                if (colour.HasValue) v.style.color = colour.Value;
            }

            var now = traffic.Clock.Minutes;
            if (_cardKind == "stop")
            {
                var stop = source.Shuttle.stops.FirstOrDefault(s => s.id == _cardId);
                if (stop == null) { HideCard(); return; }
                Text("셔틀 정류장 · " + stop.id, "tw-search-meta", titleBox);
                Text(stop.name, "tw-search-title", titleBox).style.fontSize = 16;
                var routes = source.Shuttle.routes.Where(r => r.stops.Contains(stop.id)).ToList();
                foreach (var route in routes)
                {
                    var service = source.Schedule.routes.FirstOrDefault(x => x.route == route.id);
                    Fact("정차 노선", route.id + " " + route.name, route.Colour);
                    var directions = new List<string>();
                    if (route.stops.Last() != stop.id) directions.Add(StopName(route.stops.Last()) + " 방면");
                    if (route.stops.First() != stop.id) directions.Add(StopName(route.stops.First()) + " 방면");
                    Fact("운행 방향", string.Join(" · ", directions));
                    Fact("배차 간격", $"공시 {route.headway_min}분" + (service != null && service.effective_headway_min > 0 ? $" · 운행 계획 {service.effective_headway_min:0.#}분" : string.Empty));
                    var next = source.Schedule.trips.Where(t => t.route == route.id)
                        .Select(t => (Trip: t, Index: Array.FindIndex(t.stops, x => x.stop == stop.id)))
                        .Where(x => x.Index >= 0 && x.Index < x.Trip.stops.Length - 1 && x.Trip.stops[x.Index].dep >= now)
                        .OrderBy(x => x.Trip.stops[x.Index].arr).FirstOrDefault();
                    Fact("다음 도착", next.Trip != null
                        ? SimulationClock.Text(next.Trip.stops[next.Index].arr) + $" ({NavigationState.Minutes(next.Trip.stops[next.Index].arr - now)} 뒤) · 시뮬레이션"
                        : "오늘 운행 종료");
                    var running = source.Schedule.trips.Any(t => t.route == route.id && t.stops[0].dep <= now && t.stops[t.stops.Length - 1].arr >= now);
                    Fact("운행 상태", running ? "운행 중" : next.Trip != null ? "운행 전" : "운행 종료");
                    if (service?.basis == "가정") Fact("데이터", "운행 계획은 가정 데이터(ERP 차량 운행 계획)", new Color(1f, .8f, .5f));
                }

                if (routes.Count == 0) Fact("정차 노선", "없음");
            }
            else
            {
                var vehicle = traffic.Vehicle(_cardId);
                if (vehicle == null) { HideCard(); return; }
                var state = source.Fleet.State(_cardId, now);
                var route = source.Shuttle.routes.FirstOrDefault(r => r.id == vehicle.route);
                Text(vehicle.vehicle_type + " · " + vehicle.plate_no, "tw-search-meta", titleBox);
                Text(vehicle.name, "tw-search-title", titleBox).style.fontSize = 16;
                if (route != null) Fact("노선", route.id + " " + route.name, route.Colour);
                Fact("상태", state.State ?? "-");
                if (state.NextStop != null) Fact("다음 정류장", StopName(state.NextStop) + (state.NextArrival > 0 ? " · " + SimulationClock.Text(state.NextArrival) : string.Empty));
                if (state.Speed > 0) Fact("속도", state.Speed.ToString("0") + " km/h");
                Fact("위치", "운행 계획으로 계산한 시뮬레이션 위치", new Color(1f, .8f, .5f));
                var id = _cardId;
                var row = Row(_card, 8);
                Small("3D 상세 보기", () => Application.OpenURL(PortalBase() + "/shuttle/?bus=" + Uri.EscapeDataString(id)), row, grow: true);
            }
        }

        private static string StopName(string id) => YardSpatialView.Active?.Source?.Shuttle.stops.FirstOrDefault(s => s.id == id)?.name ?? id;

        /// <summary>The portal hosting the 3D vehicle detail: the page's own origin in the browser, the local portal on desktop.</summary>
        private static string PortalBase() => WebHost.IsBrowser && !string.IsNullOrEmpty(WebHost.ErpUrl) ? WebHost.ErpUrl : "http://127.0.0.1:8080";

        // ------------------------------------------------------------------ route

        private void StartFromCommandLine()
        {
            SetOpen(true);
            _startOpen = false;
            if (_startFile != null)
            {
                var file = _startFile;
                _startFile = null;
                try
                {
                    _result = YardSpatial.ParseRoute(System.IO.File.ReadAllText(file));
                    foreach (var (end, point) in new[] { ("from", _result.@from), ("to", _result.to) })
                    {
                        _ends[end] = point;
                        _fields[end].SetValueWithoutNotify(point.name);
                        _markers.SetEnd(end == "from", ShipCoordinates.YardToUnity(point.x, point.y, YardLayout.QuayLevel));
                    }

                    var args = Environment.GetCommandLineArgs();
                    _focusPlan = Array.IndexOf(args, OrbitCameraRig.CameraArgument) < 0;
                    ShowResult();
                }
                catch (Exception error) when (error is System.IO.IOException || error is ArgumentException)
                {
                    Status("경로 파일을 읽지 못했습니다.", true);
                }
            }

            if (_startRoute != null)
            {
                var places = Places.ToList();
                RoutePoint Point(string reference) => places.Where(p => p.@ref == reference).Select(ToPoint).FirstOrDefault() ??
                                                      new RoutePoint { @ref = reference, name = reference };
                var route = _startRoute;
                _startRoute = null;
                SetEnd("from", Point(route[0]));
                SetEnd("to", Point(route[1]));
            }
        }

        private async void Run()
        {
            if (!_ends.TryGetValue("from", out var from) || !_ends.TryGetValue("to", out var to)) return;
            var source = YardSpatialView.Active?.Source;
            if (source == null) return;
            _request?.Cancel();
            var request = _request = new CancellationTokenSource();
            if (_notice == null) Status("경로를 찾는 중입니다.", false);
            try
            {
                var at = YardSpatial.YardNow();   // leave now (yard local time)
                var result = await source.Route(from.@ref, to.@ref, at, request.Token);
                if (request != _request) return;
                _result = result;
                ShowResult();
            }
            catch (InvalidOperationException error)
            {
                if (request != _request) return;
                _result = null;
                Status(error.Message, true);
            }
            catch (Exception error)
            {
                if (request != _request) return;
                Debug.LogWarning("[ShipyardTwin] route request failed: " + error.GetType().Name);
                Status("ERP에 연결하지 못했습니다.", true);
            }
        }

        /// <summary>The option of the chosen mode (walk, or walk + shuttle when there is one).</summary>
        private int PickOption()
        {
            var options = _result?.options ?? Array.Empty<RouteOptionRow>();
            var i = Array.FindIndex(options, o => o.mode == _mode);
            return i >= 0 ? i : Array.FindIndex(options, o => o.mode == "walk");
        }

        private void ShowResult()
        {
            var notice = _notice;
            _option = PickOption();
            if (_result == null || _option < 0)
            {
                Status(_result?.notes.Length > 0 ? string.Join(" ", _result.notes) : "경로를 찾지 못했습니다.", true);
                return;
            }

            Status(notice ?? (_mode == "shuttle" && _result.options[_option].mode != "shuttle" ? "지금 탈 수 있는 셔틀이 없어 도보 경로를 보여 줍니다." : _result.at + " 출발 기준"), notice != null);
            ShowOption(_option);
        }

        private static string Km(float metres) => NavigationState.Km(metres);

        private static readonly Dictionary<string, string> Kinds = new Dictionary<string, string>
        {
            { "walk", "도보" }, { "wait", "대기" }, { "ride", "셔틀" }, { "drive", "차량" },
        };

        /// <summary>One line per option: "도보 120 m › 대기 3분 › A 2정거장 › 도보 40 m".</summary>
        public static string Flow(RouteOptionRow option) => string.Join(" › ", option.legs.Select(leg =>
            leg.kind == "ride" ? leg.route + " " + leg.stop_count + "정거장" :
            leg.kind == "wait" ? "대기 " + Mathf.RoundToInt(leg.minutes) + "분" :
            (Kinds.TryGetValue(leg.kind, out var k) ? k : leg.kind) + " " + Km(leg.distance_m)));

        private static Vector3 World(Vector2 p) => ShipCoordinates.YardToUnity(p.x, p.y, YardLayout.QuayLevel);

        private static Vector3[] Points(RouteLegRow leg)
        {
            var points = new Vector3[leg.path_xy.Length / 2];
            for (var i = 0; i < points.Length; i++) points[i] = World(new Vector2(leg.path_xy[2 * i], leg.path_xy[2 * i + 1])) + Vector3.up * 2f;
            return points;
        }

        /// <summary>
        /// One option on the map and as a step list: walking legs with walking figures, each ride with a bus circle
        /// (route colour), and where to get on, get off or change buses.
        /// </summary>
        private void ShowOption(int index)
        {
            _options.Clear();
            _steps.Clear();
            var options = _result?.options ?? Array.Empty<RouteOptionRow>();
            var selected = index >= 0 && index < options.Length ? options[index] : null;
            YardSpatialView.Active?.ShowPlan(_result, selected, _focusPlan);
            _focusPlan = true;
            _markers.RouteStops.Clear();
            _markers.RouteBuses.Clear();
            var icons = new List<(MapMarkerLayer.RouteIcon, Vector3, string, Color)>();
            var journey = new List<(Vector3[], bool, Color)>();
            if (selected == null)
            {
                _summary.style.display = DisplayStyle.None;
                _markers.SetRouteIcons(icons);
                _markers.SetJourney(journey);
                return;
            }

            var rides = selected.legs.Where(l => l.kind == "ride").ToList();
            foreach (var leg in rides)
            {
                foreach (var stop in leg.stop_times) _markers.RouteStops.Add(stop.stop);
                if (leg.vehicle != null && !string.IsNullOrEmpty(leg.vehicle.id)) _markers.RouteBuses.Add(leg.vehicle.id);
            }

            for (var i = 0; i < selected.legs.Length; i++)
            {
                var leg = selected.legs[i];
                if (leg.path_xy.Length >= 4 && leg.kind != "wait")
                    journey.Add((Points(leg), leg.kind == "ride", YardSpatial.ParseColor(leg.color, Color.gray)));
                if (leg.kind == "ride" && leg.path_xy.Length >= 4)
                {
                    var colour = YardSpatial.ParseColor(leg.color, Color.gray);
                    var previous = rides.IndexOf(leg) > 0 ? rides[rides.IndexOf(leg) - 1] : null;
                    var transfer = previous != null && previous.alight != null && leg.board != null &&
                                   Vector2.Distance(new Vector2(previous.alight.x, previous.alight.y), new Vector2(leg.board.x, leg.board.y)) < 80f;
                    var board = World(new Vector2(leg.board.x, leg.board.y));
                    icons.Add(transfer
                        ? (MapMarkerLayer.RouteIcon.Transfer, board, "환승 " + previous.route + " → " + leg.route, colour)
                        : (MapMarkerLayer.RouteIcon.Board, board, leg.board.name + " 승차 · " + leg.route, colour));
                    var next = rides.IndexOf(leg) + 1 < rides.Count ? rides[rides.IndexOf(leg) + 1] : null;
                    var changesNext = next != null && Vector2.Distance(new Vector2(leg.alight.x, leg.alight.y), new Vector2(next.board.x, next.board.y)) < 80f;
                    if (!changesNext) icons.Add((MapMarkerLayer.RouteIcon.Alight, World(new Vector2(leg.alight.x, leg.alight.y)), leg.alight.name + " 하차", colour));
                }
            }

            _markers.SetRouteIcons(icons);
            _markers.SetJourney(journey);
            _summary.style.display = DisplayStyle.Flex;
            _summary.text = $"{Mathf.RoundToInt(selected.total_min)}분 · {Km(selected.distance_m)} · {selected.arrive} 도착";
            var parts = new List<string> { "도보 " + NavigationState.Minutes(selected.walk_min) };
            if (selected.mode == "shuttle") parts.Add("셔틀 " + NavigationState.Minutes(selected.ride_min) + (selected.wait_min > .5f ? " · 대기 " + NavigationState.Minutes(selected.wait_min) : string.Empty) + (selected.transfers > 0 ? " · 환승 " + selected.transfers + "회" : string.Empty));
            Text(string.Join(" · ", parts), "tw-search-meta", _options);

            // Step list: walking and riding with the same icons as the map, and the stops in between, joined by one
            // line in each leg's colour (도보 파랑 → 승차 → 노선 색 → 하차 → 도보 → 도착).
            _lineIn = null;
            for (var i = 0; i < selected.legs.Length; i++)
            {
                var leg = selected.legs[i];
                if (leg.kind == "wait") continue;
                if (leg.kind == "ride")
                {
                    var colour = YardSpatial.ParseColor(leg.color, Color.gray);
                    var wait = i >= 1 && selected.legs[i - 1].kind == "wait" ? selected.legs[i - 1] : null;
                    var changes = rides.IndexOf(leg) > 0;
                    Step("stop", changes ? new Color(1f, .74f, .2f) : colour, (changes ? "환승 · " : "승차 · ") + leg.board.name,
                        $"{leg.route} {leg.route_name} · {leg.headsign} 방면 · {SimulationClock.Text(leg.t0)} 출발" + (wait != null && wait.minutes >= 1 ? $" (대기 {Mathf.RoundToInt(wait.minutes)}분)" : string.Empty), colour);
                    Step("bus", colour, $"{leg.route} 셔틀 {leg.stop_count}정거장 · {Mathf.RoundToInt(leg.minutes)}분", leg.vehicle != null && !string.IsNullOrEmpty(leg.vehicle.name) ? leg.vehicle.name + " (운행 계획 기준)" : null, colour);
                    var next = rides.IndexOf(leg) + 1 < rides.Count ? rides[rides.IndexOf(leg) + 1] : null;
                    if (next == null || Vector2.Distance(new Vector2(leg.alight.x, leg.alight.y), new Vector2(next.board.x, next.board.y)) >= 80f)
                        Step("stop", new Color(.13f, .19f, .25f), "하차 · " + leg.alight.name, SimulationClock.Text(leg.t1) + " 도착", i + 1 < selected.legs.Length ? WalkLine : colour);
                }
                else
                {
                    Step(leg.kind == "drive" ? "drive" : "walk", new Color(.12f, .44f, .88f),
                        $"{(leg.kind == "drive" ? "차량" : "도보")} {Km(leg.distance_m)} · {Mathf.Max(1, Mathf.RoundToInt(leg.minutes))}분",
                        leg.to != null ? EndName(null, leg.to) + "까지" : null, WalkLine);
                }
            }

            Step("end", MapMarkerLayer.Destination, "도착 · " + EndName("to", _result.to), selected.arrive, null);
        }

        /// <summary>The name the user chose for an end ("후판 창고 부근"), not the ERP's raw map-point label.</summary>
        private string EndName(string which, RoutePoint point)
        {
            foreach (var end in which != null ? new[] { which } : Ends)
                if (_ends.TryGetValue(end, out var chosen) && point != null && (chosen.@ref == point.@ref || which != null)) return chosen.name;
            return point?.name ?? "도착지";
        }

        private static readonly Color WalkLine = new Color(.12f, .44f, .88f);

        /// <summary>The line colour leaving the previous step row; the next row draws it into its icon.</summary>
        private Color? _lineIn;

        /// <summary>
        /// A step row: an icon circle (walk, bus, stop, end) on the connecting line, a title and a detail line.
        /// The line comes in from the previous row in its colour and leaves in <paramref name="lineOut"/>; null ends it.
        /// </summary>
        private void Step(string kind, Color colour, string title, string sub, Color? lineOut)
        {
            var row = Row(_steps, 0);
            row.style.alignItems = Align.Stretch;
            var size = kind == "bus" || kind == "walk" ? 26f : 16f;
            const float centre = 4f + 13f;
            var rail = new VisualElement { pickingMode = PickingMode.Ignore };
            rail.style.width = 26;
            rail.style.marginRight = 10;
            rail.style.flexShrink = 0;
            rail.style.alignItems = Align.Center;
            rail.style.paddingTop = centre - size / 2f;
            foreach (var (line, top) in new[] { (_lineIn, true), (lineOut, false) })
            {
                if (line == null) continue;
                var bar = new VisualElement { pickingMode = PickingMode.Ignore };
                bar.style.position = Position.Absolute;
                bar.style.width = 4;
                bar.style.left = 11;
                bar.style.top = top ? 0 : centre;
                if (top) bar.style.height = centre;
                else bar.style.bottom = 0;
                bar.style.backgroundColor = line.Value;
                rail.Add(bar);
            }

            _lineIn = lineOut;
            var mark = new VisualElement();
            mark.style.width = mark.style.height = size;
            Round(mark, size / 2f);
            mark.style.backgroundColor = kind == "walk" ? Color.white : colour;
            var edge = kind == "walk" ? colour : Color.white;
            mark.style.borderTopWidth = mark.style.borderBottomWidth = mark.style.borderLeftWidth = mark.style.borderRightWidth = 2;
            mark.style.borderTopColor = mark.style.borderBottomColor = mark.style.borderLeftColor = mark.style.borderRightColor = edge;
            mark.style.alignItems = Align.Center;
            mark.style.justifyContent = Justify.Center;
            if (kind == "bus") mark.Add(MapMarkerLayer.BusPictogram(16, Color.white, colour));
            else if (kind == "walk")
            {
                var icon = Icon("walk", null);
                icon.style.width = icon.style.height = 15;
                icon.style.color = kind == "bus" ? Color.white : colour;
                mark.Add(icon);
            }

            rail.Add(mark);
            row.Add(rail);
            var text = new VisualElement();
            text.style.flexShrink = 1;
            text.style.paddingTop = 4;
            text.style.paddingBottom = 10;
            text.style.minHeight = 34;
            var head = Text(title, "tw-search-title", text);
            head.style.fontSize = 13;
            if (!string.IsNullOrEmpty(sub)) Text(sub, "tw-search-sub", text);
            row.Add(text);
        }

        /// <summary>An open card (next arrivals, bus state) refreshes twice a second.</summary>
        private void UpdateLive()
        {
            if (Time.unscaledTime < _nextLive) return;
            _nextLive = Time.unscaledTime + .5f;
            if (_cardKind != null) RenderCard();
        }
    }
}
