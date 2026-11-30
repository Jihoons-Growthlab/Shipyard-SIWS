using UnityEngine;
using UnityEngine.UIElements;

namespace ShipyardTwin
{
    /// <summary>
    /// 걸어보기 starts where the user chooses: pressing the top-bar button (when not walking) asks for a point in the yard,
    /// a marker under the pointer shows whether the ground there is walkable (yard walk surfaces only), and a click
    /// starts the walk at that point (<see cref="OrbitCameraRig.WalkStart"/>). Esc, the button again or 취소 cancels.
    /// Leaving a walk still goes through the button as before. Drags move the camera and do not pick.
    /// </summary>
    [RequireComponent(typeof(UIDocument))]
    public sealed class WalkStartPicker : MonoBehaviour
    {
        private const float ClickSlopPixels = 8f;
        private static readonly Color Valid = new Color(.12f, .44f, .88f), Invalid = new Color(.45f, .5f, .55f);

        private VisualElement _root, _banner, _cursor;
        private Button _walkButton;
        private Label _hint, _cursorNote;
        private OrbitCameraRig _rig;
        private bool _pressValid, _hasGround;
        private Vector2 _pressAt;
        private Vector3 _ground;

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
            _pressValid = false;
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
            _hasGround = !overUi && Ground(mouse, out _ground);
            PlaceCursor(mouse, overUi);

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

        /// <summary>A click at a screen point (pixels, origin bottom left) while picking.</summary>
        public void PickAt(Vector2 screen)
        {
            _hasGround = Ground(screen, out _ground);
            if (!_hasGround)
            {
                _hint.text = "야드 안의 도로나 바닥을 선택해 주세요 (건물 위·바다·야드 밖 제외)";
                return;
            }

            Rig.WalkStart = _ground;
            if (Rig.SetWalking(true)) SetPicking(false);
            else _hint.text = "그 위치 근처에서 걸을 공간을 찾지 못했습니다. 다른 곳을 선택해 주세요";
        }

        private void LateUpdate()
        {
            // A picking click must not open an object's popup (the camera rig selects on click).
            if (Picking && ObjectDetailView.Active != null && ObjectDetailView.Active.IsOpen) ObjectDetailView.Active.Close();
        }

        private static readonly float[] Near = { 0f, 4f, 8f, 13f, 20f };

        /// <summary>
        /// The yard walk surface at the pointer, seen from above like the walk spawn does: the clicked point, or the
        /// closest walkable ground within 20 m of it (a click on a dock wall, a crane or a small roof). Sea, land
        /// outside the yard and large buildings do not count.
        /// </summary>
        private static bool Ground(Vector2 screen, out Vector3 point)
        {
            point = default;
            var camera = Camera.main;
            if (camera == null) return false;
            if (!Physics.Raycast(camera.ScreenPointToRay(screen), out var hit, 50000f, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore))
                return false;
            foreach (var radius in Near)
            {
                var directions = radius == 0f ? 1 : 8;
                for (var i = 0; i < directions; i++)
                {
                    var at = hit.point + Quaternion.Euler(0f, i * 45f, 0f) * Vector3.forward * radius;
                    var from = new Vector3(at.x, YardLayout.QuayLevel + 155f, at.z);
                    if (Physics.Raycast(from, Vector3.down, out var down, 200f, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore) &&
                        down.normal.y >= .72f && down.point.y > YardLayout.SeaLevel + .5f && down.collider.TryGetComponent<YardWalkSurface>(out _))
                    {
                        point = down.point;
                        return true;
                    }
                }
            }

            return false;
        }

        private void PlaceCursor(Vector2 screen, bool overUi)
        {
            if (overUi || _root.panel == null)
            {
                _cursor.style.display = DisplayStyle.None;
                return;
            }

            var at = RuntimePanelUtils.ScreenToPanel(_root.panel, new Vector2(screen.x, Screen.height - screen.y));
            _cursor.style.display = DisplayStyle.Flex;
            _cursor.style.translate = new Translate(at.x, at.y);
            var disc = _cursor[0];
            var colour = _hasGround ? Valid : Invalid;
            disc.style.backgroundColor = Color.white;
            disc.style.borderTopColor = disc.style.borderBottomColor = disc.style.borderLeftColor = disc.style.borderRightColor = colour;
            disc[0].style.color = colour;
            disc.style.opacity = _hasGround ? 1f : .75f;
            _cursorNote.text = _hasGround ? "여기서 걷기 시작" : "선택할 수 없는 곳";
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
