using UnityEngine;
using UnityEngine.UIElements;

namespace ShipyardTwin
{
    /// <summary>
    /// 걸어보기 starts where the user chooses: pressing the top-bar button (when not walking) asks for a point in the yard.
    /// Under the pointer a marker previews the start with the walk's own test (<see cref="YardWalking.TryFindStart"/>:
    /// yard walk surface, room for the body, a step possible both ways, within 20 m of the pointer; never from a pointer
    /// on the water): a static blue pin snapped to where the walker will stand, or grey when there is none. A click (press and release
    /// off the dashboard, hardly moved) starts the walk exactly there (<see cref="OrbitCameraRig.TryWalkFrom"/>); a click
    /// elsewhere only says why and keeps picking — it never falls back to the map pivot or the dock.
    /// Esc, the button again or 취소 cancels. Leaving a walk still goes through the button as before. Drags move the
    /// camera and do not pick.
    /// </summary>
    [RequireComponent(typeof(UIDocument))]
    public sealed class WalkStartPicker : MonoBehaviour
    {
        private const float ClickSlopPixels = 8f, ProbeSeconds = 0.2f, SnapNoteMetres = 1.5f;
        private static readonly Color Valid = new Color(.12f, .44f, .88f), Invalid = new Color(.45f, .5f, .55f);

        private VisualElement _root, _banner, _cursor;
        private Button _walkButton;
        private Label _hint, _cursorNote;
        private OrbitCameraRig _rig;
        private bool _pressValid, _hasGround;
        private Vector2 _pressAt, _probedAt;
        private Vector3 _ground, _pointed;
        private float _probeUntil;
        private int _startedFrame = -1;

        public bool Picking { get; private set; }

        private void Start()
        {
            _root = GetComponent<UIDocument>().rootVisualElement;
            _walkButton = _root?.Q<Button>("nav-walk");
            if (_walkButton == null) return;
            // Ahead of the button's own handler: while not walking the press starts (or cancels) picking instead.
            _root.RegisterCallback<PointerDownEvent>(e => Intercept(e, false), TrickleDown.TrickleDown);
            _root.RegisterCallback<MouseDownEvent>(e => Intercept(e, false), TrickleDown.TrickleDown);
            _root.RegisterCallback<PointerUpEvent>(e => Intercept(e, true), TrickleDown.TrickleDown);
            _root.RegisterCallback<MouseUpEvent>(e => Intercept(e, false), TrickleDown.TrickleDown);
            _root.RegisterCallback<ClickEvent>(e => Intercept(e, false), TrickleDown.TrickleDown);
            BuildBanner();
            BuildCursor();
        }

        private void Intercept(EventBase evt, bool act)
        {
            if (!(evt.target is VisualElement target) || !(target == _walkButton || _walkButton.Contains(target))) return;
            if (Rig == null || Rig.IsWalking) return;
            evt.StopImmediatePropagation();
            if (act) SetPicking(!Picking);
        }

        private OrbitCameraRig Rig => _rig != null ? _rig : _rig = FindFirstObjectByType<OrbitCameraRig>();

        private void SetPicking(bool on)
        {
            Picking = on;
            _banner.style.display = on ? DisplayStyle.Flex : DisplayStyle.None;
            _cursor.style.display = DisplayStyle.None;
            _walkButton.EnableInClassList("tw-walk-button--on", on);
            _pressValid = _hasGround = false;
            _probeUntil = 0f;
            if (!on) return;
            var finder = GetComponent<DashboardRouteFinder>();
            if (finder != null && finder.IsOpen) finder.SetOpen(false);   // its map clicks pick route ends
            _hint.text = "걷기 시작할 위치를 야드에서 클릭하세요";
        }

        /// <summary>Command line (checks): <c>-shipyard-walk-pick "x,y"</c> presses 걸어보기 and clicks that screen point.</summary>
        public const string PickArgument = "-shipyard-walk-pick";
        private Vector2? _replay;
        private float _replayAt;

        private void Update()
        {
            if (_replayAt == 0f)
            {
                _replayAt = -1f;
                var args = System.Environment.GetCommandLineArgs();
                var i = System.Array.IndexOf(args, PickArgument);
                if (i >= 0 && i + 1 < args.Length && args[i + 1].Split(',') is var xy && xy.Length == 2 &&
                    float.TryParse(xy[0], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var x) &&
                    float.TryParse(xy[1], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var y))
                {
                    _replay = new Vector2(x, Screen.height - y);
                    _replayAt = Time.unscaledTime + 10f;
                }
            }

            if (_replay is Vector2 point && _replayAt > 0f && Time.unscaledTime >= _replayAt)
            {
                if (!Picking) { SetPicking(true); _replayAt = Time.unscaledTime + 5f; }
                else { _replay = null; PickAt(point); }
            }

            if (!Picking) return;
            if (Rig == null || Rig.IsWalking || Input.GetKeyDown(KeyCode.Escape))
            {
                SetPicking(false);
                return;
            }

            var mouse = (Vector2)Input.mousePosition;
            var overUi = DashboardShellView.PointerOverUi;
            if (overUi)
            {
                _hasGround = false;
                _probeUntil = 0f;   // probe again as soon as the pointer leaves the dashboard
            }
            else if (Time.unscaledTime >= _probeUntil || (mouse - _probedAt).sqrMagnitude > 4f)
            {
                // The start test casts a few capsules per candidate: once per pointer move (or a fifth of a second).
                _probedAt = mouse;
                _probeUntil = Time.unscaledTime + ProbeSeconds;
                _hasGround = Ground(mouse, Rig.WalkHeading, out _ground, out _pointed);
            }
            PlaceCursor(mouse, overUi);

            // A second finger is a camera gesture, not a pick.
            if (Input.touchCount > 1) _pressValid = false;
            if (Input.GetMouseButtonDown(0))
            {
                _pressAt = mouse;
                _pressValid = !overUi;
            }

            if (Input.GetMouseButton(0) && (mouse - _pressAt).magnitude > ClickSlopPixels) _pressValid = false;
            if (!Input.GetMouseButtonUp(0) || !_pressValid) return;
            _pressValid = false;
            PickAt(mouse);
        }

        /// <summary>
        /// A click at a screen point (pixels, origin bottom left) while picking. Over the dashboard it does nothing; on
        /// ground without room it explains and keeps picking; otherwise the walk starts there.
        /// </summary>
        public void PickAt(Vector2 screen)
        {
            if (!Picking || Rig == null || Rig.IsWalking) return;
            // Released over a panel or button (the press started on the map): not a map click.
            if (DashboardShellView.IsScreenPointOverUi(screen)) return;
            _hasGround = Ground(screen, Rig.WalkHeading, out _ground, out _pointed);
            _probeUntil = 0f;
            if (!_hasGround)
            {
                _hint.text = "걸을 수 있는 야드 바닥을 선택해 주세요 (건물 위·바다·야드 밖·좁은 틈 제외)";
                return;
            }

            if (Rig.TryWalkFrom(_ground))
            {
                _startedFrame = Time.frameCount;
                SetPicking(false);
            }
            else
            {
                _hasGround = false;
                _hint.text = "그 위치에서 걸을 공간을 찾지 못했습니다. 다른 곳을 선택해 주세요";
            }
        }

        private void LateUpdate()
        {
            // A picking click must not open an object's popup (the camera rig selects on click), also in the frame the
            // click started the walk.
            if ((Picking || _startedFrame == Time.frameCount) && ObjectDetailView.Active != null && ObjectDetailView.Active.IsOpen)
                ObjectDetailView.Active.Close();
        }

        /// <summary>
        /// Where a walk picked at this screen point starts: the yard point under the pointer
        /// (<paramref name="pointed"/>), then the walk's own start test around it (<see cref="YardWalking.TryFindStart"/>),
        /// the same one <see cref="OrbitCameraRig.TryWalkFrom"/> uses. Sea, land outside the yard, roofs of large
        /// buildings and gaps too narrow for the body do not count.
        /// </summary>
        private static bool Ground(Vector2 screen, float heading, out Vector3 start, out Vector3 pointed)
        {
            start = pointed = default;
            var camera = Camera.main;
            if (camera == null) return false;
            if (!Physics.Raycast(camera.ScreenPointToRay(screen), out var hit, 50000f, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore))
                return false;
            pointed = hit.point;
            return StartFromHit(hit.point, heading, out start);
        }

        /// <summary>
        /// The start for a pointer hit: water (the sea occluder or anything at sea level) is never a start, even beside a
        /// quay — the 20 m search must not carry a click on the water onto the shore (same cutoff as the walk's ground
        /// test). Otherwise <see cref="YardWalking.TryFindStart"/> around the hit.
        /// </summary>
        internal static bool StartFromHit(Vector3 hit, float heading, out Vector3 start)
        {
            start = default;
            if (hit.y <= YardLayout.SeaLevel + .5f) return false;
            return YardWalking.TryFindStart(hit, heading, out start);
        }

        private void PlaceCursor(Vector2 screen, bool overUi)
        {
            if (overUi || _root.panel == null)
            {
                _cursor.style.display = DisplayStyle.None;
                return;
            }

            // Valid: the marker sits where the walker will stand (snapped to walkable ground near the pointer).
            var camera = Camera.main;
            var anchor = screen;
            var snapped = false;
            if (_hasGround && camera != null)
            {
                var start = camera.WorldToScreenPoint(_ground);
                if (start.z > 0f) anchor = start;
                var flat = new Vector2(_ground.x - _pointed.x, _ground.z - _pointed.z);
                snapped = flat.magnitude > SnapNoteMetres;
            }

            var at = RuntimePanelUtils.ScreenToPanel(_root.panel, new Vector2(anchor.x, Screen.height - anchor.y));
            _cursor.style.display = DisplayStyle.Flex;
            _cursor.style.translate = new Translate(at.x, at.y);
            var disc = _cursor[0];
            var colour = _hasGround ? Valid : Invalid;
            disc.style.backgroundColor = Color.white;
            disc.style.borderTopColor = disc.style.borderBottomColor = disc.style.borderLeftColor = disc.style.borderRightColor = colour;
            disc[0].style.color = colour;
            disc.style.opacity = _hasGround ? 1f : .75f;
            _cursorNote.text = !_hasGround ? "걸을 수 없는 곳" : snapped ? "가까운 바닥에서 시작" : "여기서 걷기 시작";
            _cursorNote.style.backgroundColor = _hasGround ? Valid : Invalid;
        }

        private void BuildBanner()
        {
            _banner = new VisualElement { name = "walk-start-banner" };
            var s = _banner.style;
            s.position = Position.Absolute;
            s.top = 64;
            s.left = new Length(50, LengthUnit.Percent);
            s.translate = new Translate(new Length(-50, LengthUnit.Percent), 0);
            s.flexDirection = FlexDirection.Row;
            s.alignItems = Align.Center;
            s.backgroundColor = new Color(.06f, .1f, .15f, .94f);
            s.paddingLeft = 14;
            s.paddingRight = 6;
            s.paddingTop = s.paddingBottom = 6;
            s.borderTopLeftRadius = s.borderTopRightRadius = s.borderBottomLeftRadius = s.borderBottomRightRadius = 10;
            s.borderTopWidth = s.borderBottomWidth = s.borderLeftWidth = s.borderRightWidth = 1;
            s.borderTopColor = s.borderBottomColor = s.borderLeftColor = s.borderRightColor = Valid;
            s.display = DisplayStyle.None;
            var icon = new DashboardIcon { Glyph = "walk", pickingMode = PickingMode.Ignore };
            icon.style.width = icon.style.height = 18;
            icon.style.color = new Color(.55f, .75f, 1f);
            icon.style.marginRight = 8;
            _banner.Add(icon);
            _hint = new Label { pickingMode = PickingMode.Ignore };
            _hint.style.color = Color.white;
            _hint.style.fontSize = 13;
            _hint.style.unityFontStyleAndWeight = FontStyle.Bold;
            _banner.Add(_hint);
            var cancel = new Button(() => SetPicking(false)) { text = "취소" };
            cancel.AddToClassList("tw-secondary");
            cancel.style.marginLeft = 12;
            _banner.Add(cancel);
            _root.Add(_banner);
            DashboardShellView.AddControl(_banner);   // clicks on the banner are not map clicks
        }

        private void BuildCursor()
        {
            _cursor = new VisualElement { name = "walk-start-cursor", pickingMode = PickingMode.Ignore };
            _cursor.style.position = Position.Absolute;
            _cursor.style.left = _cursor.style.top = 0;
            _cursor.style.display = DisplayStyle.None;
            var disc = new VisualElement { pickingMode = PickingMode.Ignore };
            var d = disc.style;
            d.position = Position.Absolute;
            d.width = d.height = 32;
            d.left = d.top = -16;
            d.borderTopLeftRadius = d.borderTopRightRadius = d.borderBottomLeftRadius = d.borderBottomRightRadius = 16;
            d.borderTopWidth = d.borderBottomWidth = d.borderLeftWidth = d.borderRightWidth = 3;
            d.alignItems = Align.Center;
            d.justifyContent = Justify.Center;
            var icon = new DashboardIcon { Glyph = "walk", pickingMode = PickingMode.Ignore };
            icon.style.width = icon.style.height = 18;
            disc.Add(icon);
            _cursor.Add(disc);
            _cursorNote = new Label { pickingMode = PickingMode.Ignore };
            var n = _cursorNote.style;
            n.position = Position.Absolute;
            n.top = 20;
            n.left = -60;
            n.width = 120;
            n.unityTextAlign = TextAnchor.MiddleCenter;
            n.color = Color.white;
            n.fontSize = 11;
            n.unityFontStyleAndWeight = FontStyle.Bold;
            n.paddingTop = n.paddingBottom = 2;
            n.borderTopLeftRadius = n.borderTopRightRadius = n.borderBottomLeftRadius = n.borderBottomRightRadius = 8;
            _cursor.Add(_cursorNote);
            _root.Insert(0, _cursor);
        }
    }
}
