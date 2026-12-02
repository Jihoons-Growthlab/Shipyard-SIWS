using System;
using System.Collections.Generic;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ShipyardTwin
{
    /// <summary>
    /// Third-person walker of the yard walk (<see cref="OrbitCameraRig"/> walk mode). Shows one of three display presets
    /// in a Joseon satire look (appearance only; it never touches the ERP account, its rights or titles):
    /// <list type="bullet">
    /// <item><see cref="WalkAvatar.Worker"/> (사원): the common 사원 model — headband, ragged beige hemp clothes, tired
    /// face, with a hard hat, reflective vest bands, gloves and work boots — standing, walking and running
    /// (<see cref="StaffPreset"/>).</item>
    /// <item><see cref="WalkAvatar.Steward"/> (관리자): rides on a crawling 사원 and dangles a coin in front of him
    /// (<see cref="ManagerRidePreset"/>).</item>
    /// <item><see cref="WalkAvatar.Master"/> (임원): two 사원 pull a cart, a 관리자 runs alongside cracking a whip in the
    /// air, the 임원 dangles a money bundle from the back seat (<see cref="ExecutiveCartPreset"/>).</item>
    /// </list>
    /// Every person reuses <see cref="JoseonFigure"/> models, props come from <see cref="AvatarProps"/>, and all of it
    /// is drawn with one material and one palette texture (<see cref="AvatarKit"/>).
    /// Root <see cref="BodyRootName"/> stands exactly on the feet point, turned by the body yaw only; presets are
    /// children built on first use. Swapping keeps the root (position and heading) and settles the new preset's props.
    /// The animation is driven by the root's actual displacement (speed, acceleration, turn rate), not by the input, and
    /// nothing here moves the root, so there is a single source of movement.
    /// No colliders (Ignore Raycast layer), no hover target: object search, picking and the camera's wall check ignore it.
    /// </summary>
    internal sealed class WalkWorkerView : IDisposable
    {
        /// <summary>World-space root of the walker (empty transform, scene root, at the feet).</summary>
        public const string BodyRootName = "WalkWorker";

        private const float TeleportDistance = 3f;

        private readonly ShipPalette _palette;
        private readonly Dictionary<WalkAvatar, WalkPresetView> _presets = new Dictionary<WalkAvatar, WalkPresetView>();
        private AvatarKit _kit;
        private Transform _root;
        private WalkPresetView _preset;
        private bool _shown, _hasLast;
        private Vector3 _last;
        private float _lastYaw, _speed, _accel, _turn;

        /// <summary>The preset shown (or last shown).</summary>
        public WalkAvatar Avatar { get; private set; } = WalkAvatar.Worker;

        /// <summary>The motion the preset was last posed with (actual speed and its idle / walk / run shares).</summary>
        public Locomotion Motion { get; private set; }

        internal WalkPresetView Preset => _preset;

        /// <summary>Renderers built so far (all presets), for the mobile budget check.</summary>
        internal int RendererCount => _kit?.RendererCount ?? 0;

        internal AvatarKit Kit => _kit;

        public WalkWorkerView(ShipPalette palette) => _palette = palette ?? throw new ArgumentNullException(nameof(palette));

        /// <summary>Controller and camera numbers of a preset.</summary>
        public static WalkPresetSpec Spec(WalkAvatar avatar) => WalkPresetSpec.For(avatar);

        /// <summary>
        /// Shows this preset (built on first use). Callable again at any time, also while walking: the root keeps its
        /// position and heading, only the composition changes and its hanging props start from rest.
        /// </summary>
        public void Show(WalkAvatar avatar)
        {
            if (!Enum.IsDefined(typeof(WalkAvatar), avatar)) avatar = WalkAvatar.Worker;
            if (_root == null)
            {
                _root = AvatarKit.Empty(BodyRootName, null);
                _root.gameObject.hideFlags = HideFlags.DontSave;
            }

            _kit ??= new AvatarKit(_palette);
            if (!_presets.TryGetValue(avatar, out var preset))
            {
                preset = WalkPresetView.Create(_kit, avatar, _root);
                _kit.Bake();
                _presets[avatar] = preset;
            }

            if (_preset != preset)
            {
                if (_preset != null) _preset.Root.gameObject.SetActive(false);
                _preset = preset;
                preset.Settle();
            }

            preset.Root.gameObject.SetActive(true);
            Avatar = avatar;
            if (!_shown)
            {
                _speed = _accel = _turn = 0f;
                _hasLast = false;
                preset.Settle();
            }

            _shown = true;
            _root.gameObject.SetActive(true);
            if (_hasLast) Update(_last, _lastYaw, 0f);
        }

        /// <param name="feet">World point on the ground under the walker (moved by the controller only).</param>
        /// <param name="yaw">Body heading, degrees (Unity y rotation).</param>
        /// <param name="seconds">Frame time; 0 poses without advancing time.</param>
        public void Update(Vector3 feet, float yaw, float seconds)
        {
            if (!_shown || _preset == null) return;
            var dt = Mathf.Clamp(seconds, 0f, 0.05f);
            var jump = !_hasLast || (feet - _last).sqrMagnitude > TeleportDistance * TeleportDistance;
            var delta = jump ? Vector3.zero : feet - _last;
            delta.y = 0f;
            var heading = Quaternion.Euler(0f, yaw, 0f);
            var distance = Vector3.Dot(delta, heading * Vector3.forward);
            if (jump)
            {
                _speed = _accel = _turn = 0f;
                _preset.Settle();
            }
            else if (dt > 0f)
            {
                var before = _speed;
                _speed = Mathf.Lerp(_speed, distance / dt, 1f - Mathf.Exp(-12f * dt));
                if (Mathf.Abs(_speed) < 0.01f) _speed = 0f;
                _accel = Mathf.Lerp(_accel, (_speed - before) / dt, 1f - Mathf.Exp(-6f * dt));
                _turn = Mathf.Lerp(_turn, Mathf.DeltaAngle(_lastYaw, yaw) / dt, 1f - Mathf.Exp(-8f * dt));
            }

            _root.SetPositionAndRotation(feet, heading);
            Motion = new Locomotion
            {
                Speed = _speed,
                Move = Locomotion.MoveShare(_speed),
                Run = Locomotion.RunShare(_speed),
                Distance = distance,
                Time = Time.unscaledTime,
                Dt = dt,
                Accel = _accel,
                Turn = _turn,
            };
            _preset.Pose(Motion);
            _last = feet;
            _lastYaw = yaw;
            _hasLast = true;
        }

        /// <summary>Hides at once; the next <see cref="Show"/> starts from a settled stance.</summary>
        public void Hide()
        {
            _shown = false;
            if (_root != null) _root.gameObject.SetActive(false);
        }

        public void Dispose()
        {
            _shown = _hasLast = false;
            if (_root != null) Release(_root.gameObject);
            _root = null;
            _preset = null;
            _presets.Clear();
            _kit?.Dispose();
            _kit = null;
        }

        private static void Release(Object target)
        {
            if (target == null) return;
            if (Application.isPlaying) Object.Destroy(target);
            else Object.DestroyImmediate(target);
        }
    }
}
