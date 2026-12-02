using System.Collections.Generic;
using UnityEngine;

namespace ShipyardTwin
{
    /// <summary>
    /// Controller and camera numbers of a walk preset (display only: it never touches the ERP account or its rights).
    /// The rig reads them to size the walker's collision body, cap its speed, steer it and frame it.
    /// </summary>
    internal readonly struct WalkPresetSpec
    {
        /// <summary>Follow camera: aim height above the feet (m), distance factor (1 = the 사원's 4.5 m) and how far the
        /// aim sits behind the root along the body's heading (the cart trails behind its pullers).</summary>
        public readonly float CameraHeight, CameraScale, CameraBack;
        /// <summary>Collision: body radius and a second probe this far behind the root (the cart), metres.</summary>
        public readonly float BodyRadius, BodyTail;
        /// <summary>Speed cap (m/s) and turn rate (deg/s). Below 720 deg/s the body is steered like a vehicle: it moves
        /// along its own heading and turns towards the input instead of sliding sideways.</summary>
        public readonly float MaxSpeed, TurnRate;
        /// <summary>Smallest turning circle while moving (m, 0 = none): the cart cannot turn tighter than its shafts
        /// without jackknifing, so its turn rate is speed / radius, at least <see cref="InPlaceTurnRate"/>.</summary>
        public readonly float TurnRadius, InPlaceTurnRate;

        public WalkPresetSpec(float height, float scale, float back, float radius, float tail, float maxSpeed, float turnRate,
            float turnRadius = 0f, float inPlaceTurnRate = 0f)
        {
            TurnRadius = turnRadius;
            InPlaceTurnRate = inPlaceTurnRate;
            CameraHeight = height;
            CameraScale = scale;
            CameraBack = back;
            BodyRadius = radius;
            BodyTail = tail;
            MaxSpeed = maxSpeed;
            TurnRate = turnRate;
        }

        public bool Steered => TurnRate < 700f;

        /// <summary>Turn rate allowed at this actual speed (deg/s).</summary>
        public float TurnRateAt(float speed) => TurnRadius <= 0f ? TurnRate :
            Mathf.Clamp(Mathf.Abs(speed) / TurnRadius * Mathf.Rad2Deg, InPlaceTurnRate, TurnRate);

        public static WalkPresetSpec For(WalkAvatar avatar) => avatar switch
        {
            WalkAvatar.Steward => new WalkPresetSpec(1.05f, 1.2f, 0.1f, 0.42f, 0.35f, 4.5f, 220f, 2.4f, 70f),
            WalkAvatar.Master => new WalkPresetSpec(1.7f, 2.05f, 1.5f, 0.85f, 2.95f, 5.5f, 160f, 4f, 30f),
            _ => new WalkPresetSpec(1.15f, 1f, 0f, 0.26f, 0f, WalkGait.SprintSpeed, 720f),
        };
    }

    /// <summary>
    /// Chain of points (position-based dynamics) for fishing lines, the whip's lash and the tow ropes: pinned at the
    /// first point (and optionally the last), gravity, air drag, fixed segment length. It works in world space, so the
    /// hanging end lags behind accelerations and turns and swings out, then settles when the anchor stands still.
    /// Sub-stepped at ≥ 90 Hz with the anchor interpolated, and the speed is capped, so a fast run cannot make it jump.
    /// </summary>
    internal sealed class RopeChain
    {
        private readonly Vector3[] _p, _v, _q, _c;
        private readonly float _segment, _drag, _gravity;
        private Vector3 _anchor, _tail;
        private bool _ready;

        public RopeChain(int points, float length, float drag, float gravity = 9.81f)
        {
            _p = new Vector3[Mathf.Max(2, points)];
            _v = new Vector3[_p.Length];
            _q = new Vector3[_p.Length];
            _c = new Vector3[_p.Length];
            _segment = length / (_p.Length - 1);
            _drag = drag;
            _gravity = gravity;
        }

        public IReadOnlyList<Vector3> Points => _p;
        public int Count => _p.Length;
        public Vector3 End => _p[_p.Length - 1];

        /// <summary>Direction of the last segment (down along a hanging line).</summary>
        public Vector3 EndDirection
        {
            get
            {
                var d = _p[_p.Length - 1] - _p[_p.Length - 2];
                return d.sqrMagnitude > 1e-8f ? d.normalized : Vector3.down;
            }
        }

        /// <summary>Speed of the free end, m/s (for settle checks).</summary>
        public float EndSpeed => _v[_v.Length - 1].magnitude;

        /// <summary>Straight from the anchor along <paramref name="direction"/> (or to <paramref name="tail"/>), at rest.</summary>
        public void Reset(Vector3 anchor, Vector3 direction, Vector3? tail = null)
        {
            var last = _p.Length - 1;
            for (var i = 0; i <= last; i++)
            {
                _p[i] = tail.HasValue ? Vector3.Lerp(anchor, tail.Value, i / (float)last) - Vector3.up * Sag(i / (float)last, anchor, tail.Value)
                                      : anchor + direction.normalized * (_segment * i);
                _v[i] = Vector3.zero;
            }

            _anchor = anchor;
            _tail = tail ?? Vector3.zero;
            _ready = true;
        }

        private float Sag(float t, Vector3 a, Vector3 b)
        {
            var length = _segment * (_p.Length - 1);
            var span = Vector3.Distance(a, b);
            var slack = Mathf.Sqrt(Mathf.Max(0f, length * length - span * span)) * 0.5f;
            return slack * 4f * t * (1f - t);
        }

        /// <param name="anchor">World point of the first link.</param>
        /// <param name="tail">World point the last link is tied to (tow rope), or null for a free end.</param>
        public void Step(Vector3 anchor, Vector3? tail, float dt)
        {
            if (!_ready) Reset(anchor, Vector3.down, tail);
            var last = _p.Length - 1;
            if (dt <= 0f)
            {
                _p[0] = _anchor = anchor;
                if (tail.HasValue) _p[last] = _tail = tail.Value;
                return;
            }

            var steps = Mathf.Clamp(Mathf.CeilToInt(dt * 90f), 1, 6);
            var h = dt / steps;
            var keep = Mathf.Exp(-_drag * h);
            var gravity = Vector3.down * (_gravity * h);
            var fromAnchor = _anchor;
            var fromTail = _tail;
            for (var s = 1; s <= steps; s++)
            {
                var k = s / (float)steps;
                var a = Vector3.Lerp(fromAnchor, anchor, k);
                var b = tail.HasValue ? Vector3.Lerp(fromTail, tail.Value, k) : Vector3.zero;
                for (var i = 0; i <= last; i++)
                {
                    _q[i] = _p[i];
                    _v[i] = Vector3.ClampMagnitude(_v[i] * keep + gravity, 25f);
                    _p[i] += _v[i] * h;
                }

                _p[0] = a;
                if (!tail.HasValue)
                {
                    // Free end (line, lash): follow-the-leader from the anchor keeps every link exactly its length, so
                    // a swinging weight can never stretch the line.
                    for (var i = 1; i <= last; i++)
                    {
                        var d = _p[i] - _p[i - 1];
                        var placed = _p[i - 1] + (d.sqrMagnitude > 1e-10f ? d.normalized : Vector3.down) * _segment;
                        _c[i] = placed - _p[i];
                        _p[i] = placed;
                    }
                }
                else _p[last] = b;
                for (var iteration = 0; tail.HasValue && iteration < 6; iteration++)
                {
                    for (var i = 0; i < last; i++)
                    {
                        var w0 = i == 0 ? 0f : 1f;
                        var w1 = i + 1 == last ? 0f : 1f;
                        if (w0 + w1 <= 0f) continue;
                        var d = _p[i + 1] - _p[i];
                        var length = d.magnitude;
                        if (length < 1e-6f) continue;
                        var correction = d * ((length - _segment) / (length * (w0 + w1)));
                        _p[i] += correction * w0;
                        _p[i + 1] -= correction * w1;
                    }
                }

                for (var i = 0; i <= last; i++) _v[i] = (_p[i] - _q[i]) / h;
                if (!tail.HasValue)
                {
                    // Velocity correction of follow-the-leader (Müller et al. 2012): without it the pass adds energy.
                    for (var i = 1; i < last; i++) _v[i] -= 0.9f * _c[i + 1] / h;
                }
                _v[0] = Vector3.zero;
                if (tail.HasValue) _v[last] = Vector3.zero;
            }

            _anchor = anchor;
            if (tail.HasValue) _tail = tail.Value;
        }
    }

    /// <summary>Damped spring for a float (rider lean) or a vector (rod tip flex), semi-implicit Euler.</summary>
    internal struct Spring
    {
        public float X, V;

        public void Step(float target, float dt, float frequency, float damping)
        {
            if (dt <= 0f) return;
            var w = 2f * Mathf.PI * frequency;
            V += (w * w * (target - X) - 2f * damping * w * V) * dt;
            X += V * dt;
        }

        public void Reset(float x = 0f)
        {
            X = x;
            V = 0f;
        }
    }

    internal struct SpringVector
    {
        public Vector3 X, V;

        public void Step(Vector3 target, float dt, float frequency, float damping)
        {
            if (dt <= 0f) return;
            var w = 2f * Mathf.PI * frequency;
            V += (w * w * (target - X) - 2f * damping * w * V) * dt;
            X += V * dt;
        }

        public void Reset()
        {
            X = V = Vector3.zero;
        }
    }

    /// <summary>
    /// Reusable props of the walk presets, built once per preset into their own bones with the shared
    /// <see cref="AvatarKit"/> material: coin, money bundle and the 임원's cart (body, two wheels).
    /// Rods, lines, whip and tow ropes are tubes in a <see cref="LineMesh"/>.
    /// </summary>
    internal static class AvatarProps
    {
        public static readonly Color Gold = new Color(0.9f, 0.7f, 0.22f);
        public static readonly Color GoldDark = new Color(0.55f, 0.38f, 0.1f);
        public static readonly Color Bamboo = new Color(0.55f, 0.38f, 0.2f);
        public static readonly Color Line = new Color(0.9f, 0.88f, 0.8f);
        public static readonly Color RopeColor = new Color(0.62f, 0.48f, 0.28f);
        public static readonly Color Leather = new Color(0.3f, 0.18f, 0.1f);
        private static readonly Color Paper = new Color(0.86f, 0.8f, 0.62f);
        private static readonly Color PaperEdge = new Color(0.7f, 0.62f, 0.44f);
        private static readonly Color Ribbon = new Color(0.72f, 0.12f, 0.1f);
        private static readonly Color Wood = new Color(0.42f, 0.27f, 0.14f);
        private static readonly Color WoodDark = new Color(0.28f, 0.17f, 0.09f);
        private static readonly Color Iron = new Color(0.2f, 0.19f, 0.18f);
        private static readonly Color Cushion = new Color(0.4f, 0.15f, 0.42f);
        private static readonly Color Canopy = new Color(0.45f, 0.17f, 0.4f);
        private static readonly Color Lantern = new Color(1f, 0.82f, 0.42f);

        /// <summary>Brass cash coin (엽전) with a square hole, face along the bone's z; hangs from its top (+y).</summary>
        public static Transform Coin(AvatarKit kit, Transform parent)
        {
            var coin = AvatarKit.Empty("Coin", parent);
            kit.Part(coin, PrimitiveType.Cylinder, new Vector3(0f, -0.1f, 0f), Quaternion.Euler(90f, 0f, 0f), new Vector3(0.17f, 0.012f, 0.17f), Gold);
            kit.Part(coin, PrimitiveType.Cube, new Vector3(0f, -0.1f, 0f), new Vector3(0.045f, 0.045f, 0.03f), GoldDark);
            kit.Segment(coin, PrimitiveType.Cylinder, Vector3.zero, new Vector3(0f, -0.02f, 0f), 0.02f, Ribbon);   // knot
            return coin;
        }

        /// <summary>Bundle of notes tied with a red ribbon, hanging from its knot (+y).</summary>
        public static Transform MoneyBundle(AvatarKit kit, Transform parent)
        {
            var bundle = AvatarKit.Empty("MoneyBundle", parent);
            kit.Part(bundle, PrimitiveType.Cube, new Vector3(0f, -0.14f, 0f), new Vector3(0.3f, 0.17f, 0.16f), Paper);
            for (var k = 0; k < 3; k++)
                kit.Part(bundle, PrimitiveType.Cube, new Vector3(0f, -0.085f - k * 0.05f, 0.081f), new Vector3(0.3f, 0.008f, 0.002f), PaperEdge);
            kit.Part(bundle, PrimitiveType.Cube, new Vector3(0f, -0.14f, 0f), new Vector3(0.05f, 0.175f, 0.17f), Ribbon);
            kit.Part(bundle, PrimitiveType.Cube, new Vector3(0f, -0.14f, 0f), new Vector3(0.31f, 0.175f, 0.045f), Ribbon);
            kit.Part(bundle, PrimitiveType.Sphere, new Vector3(0f, -0.045f, 0f), new Vector3(0.07f, 0.05f, 0.07f), Ribbon);
            kit.Part(bundle, PrimitiveType.Cube, new Vector3(0f, -0.06f, 0f), Quaternion.Euler(0f, 0f, 30f), new Vector3(0.1f, 0.02f, 0.02f), Gold);
            return bundle;
        }

        /// <summary>
        /// Wooden two-wheeled cart with a raised back seat (상석) under a parasol. Origin: middle of the axle on the
        /// ground, +z towards the pullers; the shaft tips (tow points) are at (±0.45, 0.55, <see cref="CartShaft"/>).
        /// </summary>
        public static Transform Cart(AvatarKit kit, Transform parent, out Transform leftWheel, out Transform rightWheel)
        {
            var cart = AvatarKit.Empty("Cart", parent);
            // Bed and rails.
            kit.Part(cart, PrimitiveType.Cube, new Vector3(0f, 0.8f, 0.2f), new Vector3(1.35f, 0.09f, 1.9f), Wood);
            for (var i = 0; i < 2; i++)
            {
                var side = i == 0 ? -1f : 1f;
                kit.Part(cart, PrimitiveType.Cube, new Vector3(side * 0.66f, 1.0f, 0.2f), new Vector3(0.06f, 0.32f, 1.9f), WoodDark);
                kit.Part(cart, PrimitiveType.Cube, new Vector3(side * 0.69f, 1.0f, 0.2f), new Vector3(0.01f, 0.18f, 1.5f), Gold);
                kit.Part(cart, PrimitiveType.Cube, new Vector3(side * 0.66f, 1.18f, 0.2f), new Vector3(0.09f, 0.05f, 1.95f), Wood);
                foreach (var z in new[] { -0.7f, 1.1f })
                    kit.Part(cart, PrimitiveType.Sphere, new Vector3(side * 0.66f, 1.24f, z), Vector3.one * 0.09f, Gold);
                // Shafts from the bed to the tow points, and the hitch bar's end.
                kit.Segment(cart, PrimitiveType.Cylinder, new Vector3(side * 0.45f, 0.78f, 0.9f), new Vector3(side * 0.45f, 0.55f, CartShaft), 0.07f, WoodDark);
                kit.Part(cart, PrimitiveType.Sphere, new Vector3(side * 0.45f, 0.55f, CartShaft), Vector3.one * 0.08f, Iron);
            }

            kit.Part(cart, PrimitiveType.Cube, new Vector3(0f, 1.0f, 1.14f), new Vector3(1.35f, 0.32f, 0.05f), WoodDark);
            kit.Segment(cart, PrimitiveType.Cylinder, new Vector3(-0.5f, 0.55f, CartShaft - 0.05f), new Vector3(0.5f, 0.55f, CartShaft - 0.05f), 0.06f, WoodDark);
            kit.Segment(cart, PrimitiveType.Cylinder, new Vector3(-0.92f, WheelRadius, 0f), new Vector3(0.92f, WheelRadius, 0f), 0.07f, Iron);   // axle

            // Seat of honour at the back: base, cushion, backrest, armrests, footrest.
            kit.Part(cart, PrimitiveType.Cube, new Vector3(0f, 0.98f, -0.42f), new Vector3(0.82f, 0.3f, 0.62f), WoodDark);
            kit.Part(cart, PrimitiveType.Cube, new Vector3(0f, 1.15f, -0.42f), new Vector3(0.76f, 0.07f, 0.56f), Cushion);
            kit.Part(cart, PrimitiveType.Cube, new Vector3(0f, 1.5f, -0.74f), Quaternion.Euler(-10f, 0f, 0f), new Vector3(0.86f, 0.72f, 0.07f), Wood);
            kit.Part(cart, PrimitiveType.Cube, new Vector3(0f, 1.52f, -0.7f), Quaternion.Euler(-10f, 0f, 0f), new Vector3(0.24f, 0.28f, 0.01f), Gold);
            for (var i = 0; i < 2; i++)
            {
                var side = i == 0 ? -1f : 1f;
                kit.Part(cart, PrimitiveType.Cube, new Vector3(side * 0.42f, 1.32f, -0.42f), new Vector3(0.07f, 0.07f, 0.58f), Wood);
                kit.Part(cart, PrimitiveType.Sphere, new Vector3(side * 0.42f, 1.36f, -0.12f), Vector3.one * 0.08f, Gold);
            }

            kit.Part(cart, PrimitiveType.Cube, new Vector3(0f, 0.9f, 0.18f), new Vector3(0.6f, 0.06f, 0.3f), WoodDark);

            // Parasol behind the seat, and a lantern on the back corner.
            kit.Segment(cart, PrimitiveType.Cylinder, new Vector3(0f, 1.2f, -0.82f), new Vector3(0f, 3.0f, -0.5f), 0.04f, WoodDark);
            kit.Cone(cart, new Vector3(0f, 2.95f, -0.48f), Quaternion.Euler(-8f, 0f, 0f), new Vector3(2f, 0.13f, 2f), Canopy);
            kit.Part(cart, PrimitiveType.Sphere, new Vector3(0f, 3.12f, -0.5f), Vector3.one * 0.09f, Gold);
            for (var k = 0; k < 12; k++)
            {
                var angle = k * Mathf.PI / 6f;
                var rim = new Vector3(Mathf.Cos(angle) * 0.98f, 2.82f - 0.14f * Mathf.Sin(angle), -0.48f + Mathf.Sin(angle) * 0.98f);
                kit.Part(cart, PrimitiveType.Cube, rim + Vector3.down * 0.06f, Quaternion.Euler(0f, -angle * Mathf.Rad2Deg, 0f), new Vector3(0.05f, 0.12f, 0.02f), Gold);
            }

            kit.Part(cart, PrimitiveType.Cube, new Vector3(0.6f, 1.38f, -0.78f), new Vector3(0.16f, 0.22f, 0.16f), Lantern);
            kit.Part(cart, PrimitiveType.Cube, new Vector3(0.6f, 1.51f, -0.78f), new Vector3(0.2f, 0.04f, 0.2f), WoodDark);

            leftWheel = Wheel(kit, cart, "LeftWheel", -0.86f);
            rightWheel = Wheel(kit, cart, "RightWheel", 0.86f);
            return cart;
        }

        public const float WheelRadius = 0.6f, CartShaft = 2.4f;

        /// <summary>Spoked wheel turning about its x axis; the rim and spokes make the rotation readable.</summary>
        private static Transform Wheel(AvatarKit kit, Transform cart, string name, float x)
        {
            var wheel = AvatarKit.Empty(name, cart);
            wheel.localPosition = new Vector3(x, WheelRadius, 0f);
            const int rim = 14;
            var r = WheelRadius - 0.04f;
            for (var k = 0; k < rim; k++)
            {
                var a0 = 2f * Mathf.PI * k / rim;
                var a1 = 2f * Mathf.PI * (k + 1) / rim;
                kit.Segment(wheel, PrimitiveType.Cube, new Vector3(0f, Mathf.Cos(a0) * r, Mathf.Sin(a0) * r),
                    new Vector3(0f, Mathf.Cos(a1) * r, Mathf.Sin(a1) * r), 0.085f, k % 2 == 0 ? Wood : WoodDark);
            }

            for (var k = 0; k < 8; k++)
            {
                var a = Mathf.PI * k / 4f;
                kit.Segment(wheel, PrimitiveType.Cube, Vector3.zero, new Vector3(0f, Mathf.Cos(a) * r, Mathf.Sin(a) * r), 0.035f, WoodDark);
            }

            kit.Part(wheel, PrimitiveType.Cylinder, Vector3.zero, Quaternion.Euler(0f, 0f, 90f), new Vector3(0.18f, 0.08f, 0.18f), Iron);
            return wheel;
        }

        /// <summary>Quadratic Bézier points for a flexing rod (root-local), handle to tip, bowed upwards by <paramref name="bow"/>.</summary>
        public static void Rod(List<Vector3> points, Vector3 grip, Vector3 tip, Vector3 bow, int count = 8)
        {
            points.Clear();
            var control = (grip + tip) / 2f + bow;
            for (var i = 0; i < count; i++)
            {
                var t = i / (float)(count - 1);
                points.Add((1f - t) * (1f - t) * grip + 2f * (1f - t) * t * control + t * t * tip);
            }
        }
    }

    /// <summary>
    /// One selectable walk preset: a composition of figures and props on one root (the controller's feet point), posed
    /// every frame from the actual motion (<see cref="Locomotion"/>). The root is moved only by the rig, never here,
    /// so there is no second source of movement.
    /// </summary>
    internal abstract class WalkPresetView
    {
        protected readonly AvatarKit Kit;
        public readonly Transform Root;
        protected readonly LineMesh Lines;
        protected readonly List<Vector3> Scratch = new List<Vector3>();
        private bool _fresh = true;

        protected WalkPresetView(AvatarKit kit, Transform parent, string name)
        {
            Kit = kit;
            Root = AvatarKit.Empty(name, parent);
            Lines = kit.Lines("Lines", Root);
        }

        public static WalkPresetView Create(AvatarKit kit, WalkAvatar avatar, Transform parent) => avatar switch
        {
            WalkAvatar.Steward => new ManagerRidePreset(kit, parent),
            WalkAvatar.Master => new ExecutiveCartPreset(kit, parent),
            _ => new StaffPreset(kit, parent),
        };

        public abstract IReadOnlyList<JoseonFigure> Figures { get; }

        /// <summary>Hanging props and springs start from rest on the next <see cref="Pose"/> (preset switch, teleport).</summary>
        public void Settle() => _fresh = true;

        public void Pose(Locomotion m)
        {
            var fresh = _fresh;
            _fresh = false;
            PoseBody(m, fresh);
            Lines.Begin();
            DrawLines();
            Lines.End();
        }

        protected abstract void PoseBody(Locomotion m, bool fresh);
        protected virtual void DrawLines() { }

        protected Vector3 Local(Vector3 world) => Root.InverseTransformPoint(world);

        protected void Tube(RopeChain chain, float r0, float r1, Color color)
        {
            Scratch.Clear();
            for (var i = 0; i < chain.Count; i++) Scratch.Add(Local(chain.Points[i]));
            Lines.Tube(Scratch, Scratch.Count, r0, r1, color);
        }

        /// <summary>World acceleration felt by props: forward from speed changes, sideways from turning.</summary>
        protected Vector3 Acceleration(Locomotion m) =>
            Root.forward * m.Accel + Root.right * (m.Turn * Mathf.Deg2Rad * m.Speed);

        /// <summary>A hanging prop at the end of a line: hangs along the line, faces the root's forward.</summary>
        protected void Hang(Transform prop, RopeChain line)
        {
            var down = line.EndDirection;
            var face = Vector3.ProjectOnPlane(Root.forward, down);
            if (face.sqrMagnitude < 1e-6f) face = Vector3.ProjectOnPlane(Root.right, down);
            prop.SetPositionAndRotation(line.End, Quaternion.LookRotation(face.normalized, -down));
        }
    }

    /// <summary>
    /// 사원: the common 사원 model on its own — idle, walk and run — with its restrained safety details (hard hat,
    /// reflective vest, gloves, work boots) since it walks the yard itself.
    /// </summary>
    internal sealed class StaffPreset : WalkPresetView
    {
        private readonly JoseonFigure _staff;
        private readonly JoseonFigure[] _figures;

        public StaffPreset(AvatarKit kit, Transform parent) : base(kit, parent, nameof(WalkAvatar.Worker))
        {
            _staff = JoseonFigure.Build(kit, FigureModel.Laborer, Root, "Staff", safetyGear: true);
            _figures = new[] { _staff };
        }

        public override IReadOnlyList<JoseonFigure> Figures => _figures;

        protected override void PoseBody(Locomotion m, bool fresh)
        {
            _staff.Advance(m);
            _staff.Locomote(m);
        }
    }

    /// <summary>
    /// 관리자: rides on the back of a 사원 who crawls on hands and knees, and dangles a coin on a fishing rod in front of
    /// the carrier's eyes. The rider's torso leans with acceleration and turns (damped spring), the rod tip flexes and the
    /// coin swings on its line.
    /// </summary>
    internal sealed class ManagerRidePreset : WalkPresetView
    {
        private readonly JoseonFigure _carrier, _rider;
        private readonly JoseonFigure[] _figures;
        private readonly Transform _coin;
        private readonly RopeChain _line = new RopeChain(3, 0.85f, 2.2f);
        private Spring _lean, _roll, _bounce;
        private SpringVector _flex;
        private Vector3 _grip, _tip;

        public ManagerRidePreset(AvatarKit kit, Transform parent) : base(kit, parent, nameof(WalkAvatar.Steward))
        {
            _carrier = JoseonFigure.Build(kit, FigureModel.Laborer, Root, "Carrier");
            _carrier.Crawling = true;
            _rider = JoseonFigure.Build(kit, FigureModel.Overseer, Root, "Rider");
            _coin = AvatarProps.Coin(kit, Root);
            _figures = new[] { _carrier, _rider };
        }

        public override IReadOnlyList<JoseonFigure> Figures => _figures;
        internal Transform Coin => _coin;
        internal RopeChain Line => _line;

        protected override void PoseBody(Locomotion m, bool fresh)
        {
            if (fresh)
            {
                _lean.Reset();
                _roll.Reset();
                _bounce.Reset();
                _flex.Reset();
            }

            _carrier.HeadPitch = -30f;   // eyes on the coin
            _carrier.Advance(m);
            _carrier.Crawl(m, 1f);

            // The rider sits on the carrier's back and is carried by it: lean back when it speeds up, forward when it
            // brakes, outwards in a turn, and a little extra bounce on the carrier's steps.
            var dt = m.Dt;
            _lean.Step(Mathf.Clamp(-3.2f * m.Accel, -16f, 16f), dt, 1.6f, 0.28f);
            // Euler z > 0 tips the top to the left: in a right turn (Turn > 0) the rider swings out to the left.
            _roll.Step(Mathf.Clamp(0.05f * m.Turn * Mathf.Min(m.Speed, 3f), -14f, 14f), dt, 1.4f, 0.3f);
            var seat = _carrier.SpinePoint(new Vector3(0f, 0.24f, -0.14f));
            _bounce.Step(seat.y, dt, 3.2f, 0.35f);
            if (fresh) _bounce.Reset(seat.y);
            _rider.Root.localPosition = new Vector3(seat.x, _bounce.X + 0.02f, seat.z);
            _rider.Root.localRotation = Quaternion.Euler(0f, 0f, 0.4f * _roll.X);
            _rider.ExtraLean = 6f + _lean.X + 6f * m.Run;
            _rider.ExtraRoll = 0.6f * _roll.X;
            _rider.HeadPitch = 6f;
            _rider.Arms[1] = new ArmGoal { Hold = ArmHold.Root, Target = new Vector3(0.17f, 0.3f, 0.3f), Pole = new Vector3(1f, -0.6f, -0.3f) };
            _rider.Arms[0] = new ArmGoal { Hold = ArmHold.Root, Target = new Vector3(-0.14f, 0.02f, 0.26f), Pole = new Vector3(-1f, 0.2f, -0.4f) };
            _rider.Sit(new Vector3(-0.27f, -0.36f, 0.2f), new Vector3(0.27f, -0.36f, 0.2f), m.Time, 0f);

            // Rod: from the right hand forward and up; the tip flexes against the acceleration and with the rider's bounce.
            _grip = _rider.HandWorld(1);
            var tipRest = _rider.Root.TransformPoint(new Vector3(0.1f, 0.95f, 1.15f));
            _flex.Step(-0.045f * Acceleration(m) + Vector3.down * (0.4f * (_bounce.X - seat.y)), dt, 2.2f, 0.25f);
            _tip = tipRest + _flex.X;
            if (fresh) _line.Reset(_tip, Vector3.down);
            _line.Step(_tip, null, dt);
            Hang(_coin, _line);
        }

        protected override void DrawLines()
        {
            var up = Root.InverseTransformDirection(Vector3.up);
            AvatarProps.Rod(Scratch, Local(_grip), Local(_tip), up * 0.12f);
            Lines.Tube(Scratch, Scratch.Count, 0.016f, 0.006f, AvatarProps.Bamboo);
            Tube(_line, 0.004f, 0.004f, AvatarProps.Line);
        }
    }

    /// <summary>
    /// 임원: two 사원 pull a wooden cart by tow ropes; a 관리자 runs beside them cracking a whip in the air (no contact);
    /// the 임원 sits on the raised back seat and dangles a money bundle on a long rod in front of the 관리자.
    /// The pullers share the root's speed with different stride lengths and phases. The cart is a trailer: its shafts
    /// hang from a hitch behind the pullers and its axle follows, so in turns it swings in behind them; each wheel turns by
    /// its own travelled distance over the wheel radius. Ropes, line, lash and bundle are chains reacting to the motion.
    /// </summary>
    internal sealed class ExecutiveCartPreset : WalkPresetView
    {
        private const float Hitch = 0.55f;
        private static readonly Vector3 OverseerAt = new Vector3(1.15f, 0f, 0.45f);
        private static readonly Vector3 NobleSeat = new Vector3(0f, 1.18f, -0.42f);

        private readonly JoseonFigure _left, _right, _overseer, _noble;
        private readonly JoseonFigure[] _figures;
        private readonly Transform _cart, _leftWheel, _rightWheel, _bundle;
        private readonly RopeChain _towLeft = new RopeChain(7, 0.95f, 3f), _towRight = new RopeChain(7, 0.95f, 3f);
        private readonly RopeChain _lash = new RopeChain(9, 1.5f, 1.2f, 3f);
        private readonly RopeChain _line = new RopeChain(3, 0.8f, 1.3f);
        private Spring _nobleLean, _nobleRoll;
        private SpringVector _flex;
        private Vector3 _axle, _grip, _tip, _handleBase, _handleTip, _leftWas, _rightWas;
        private float _leftAngle, _rightAngle;

        public ExecutiveCartPreset(AvatarKit kit, Transform parent) : base(kit, parent, nameof(WalkAvatar.Master))
        {
            _left = JoseonFigure.Build(kit, FigureModel.Laborer, Root, "PullerA");
            _right = JoseonFigure.Build(kit, FigureModel.Laborer, Root, "PullerB");
            _left.Root.localPosition = new Vector3(-0.38f, 0f, 0f);
            _right.Root.localPosition = new Vector3(0.38f, 0f, 0.1f);
            _right.S.StrideScale = 1.07f;
            _right.S.Seed = 2.6f;
            _overseer = JoseonFigure.Build(kit, FigureModel.Overseer, Root, "Overseer");
            _overseer.Root.localPosition = OverseerAt;
            _overseer.S.StrideScale = 1.1f;
            _cart = AvatarProps.Cart(kit, Root, out _leftWheel, out _rightWheel);
            _noble = JoseonFigure.Build(kit, FigureModel.Noble, _cart, "Noble");
            _noble.Root.localPosition = NobleSeat;
            _bundle = AvatarProps.MoneyBundle(kit, Root);
            _figures = new[] { _left, _right, _overseer, _noble };
        }

        public override IReadOnlyList<JoseonFigure> Figures => _figures;
        internal Transform Cart => _cart;
        internal Transform Bundle => _bundle;
        internal float LeftWheelAngle => _leftAngle;
        internal float RightWheelAngle => _rightAngle;

        protected override void PoseBody(Locomotion m, bool fresh)
        {
            var dt = m.Dt;
            if (fresh)
            {
                _left.Phase = 0f;
                _right.Phase = 0.17f;   // a little out of step with the other puller
                _overseer.Phase = 0.6f;
                _nobleLean.Reset();
                _nobleRoll.Reset();
                _flex.Reset();
                _axle = Root.TransformPoint(new Vector3(0f, 0f, -Hitch - AvatarProps.CartShaft));
            }

            // Pullers: lean into the ropes, hands on the rope at the chest, eyes ahead.
            foreach (var puller in new[] { _left, _right })
            {
                puller.ExtraLean = 24f + 12f * m.Run + 6f * m.Move;
                puller.HeadPitch = -22f - 8f * m.Run;
                puller.Arms[0] = new ArmGoal { Hold = ArmHold.Spine, Target = new Vector3(-0.07f, 0.36f, 0.2f), Pole = new Vector3(-1f, -0.5f, -0.4f) };
                puller.Arms[1] = new ArmGoal { Hold = ArmHold.Spine, Target = new Vector3(0.07f, 0.4f, 0.21f), Pole = new Vector3(1f, -0.5f, -0.4f) };
                puller.Advance(m);
                puller.Locomote(m);
            }

            // Overseer: runs alongside, whirling the whip over his head; looks at the money.
            var whirl = 2f * Mathf.PI * (0.9f + 0.5f * m.Run) * m.Time;
            _overseer.ExtraLean = 6f + 4f * m.Run;
            _overseer.Arms[0] = new ArmGoal { Hold = ArmHold.Swing };
            _overseer.Arms[1] = new ArmGoal
            {
                Hold = ArmHold.Root,
                Target = new Vector3(0.3f + 0.06f * Mathf.Sin(whirl), 1.62f + 0.1f * Mathf.Sin(whirl), 0.18f + 0.18f * Mathf.Cos(whirl)),
                Pole = new Vector3(1f, -0.3f, -0.6f),
            };
            var toBundle = _overseer.Root.InverseTransformPoint(_bundle.position);
            _overseer.HeadYaw = Mathf.Clamp(Mathf.Atan2(toBundle.x, Mathf.Max(0.1f, toBundle.z)) * Mathf.Rad2Deg, -40f, 40f);
            _overseer.HeadPitch = Mathf.Clamp(-Mathf.Atan2(toBundle.y - 1.55f, new Vector2(toBundle.x, toBundle.z).magnitude) * Mathf.Rad2Deg, -25f, 10f);
            _overseer.Advance(m);
            _overseer.Locomote(m);
            _handleBase = _overseer.HandWorld(1);
            var o = _overseer.Root;
            _handleTip = _handleBase + 0.42f * (o.up + 0.55f * (Mathf.Sin(whirl) * o.right + Mathf.Cos(whirl) * o.forward)).normalized;

            // Cart: trailer behind the hitch; ground height under the axle; wheels roll by their own distance.
            var hitch = Root.TransformPoint(new Vector3(0f, 0f, -Hitch));
            var pull = hitch - _axle;
            pull.y = 0f;
            if (pull.sqrMagnitude < 1e-4f) pull = Root.forward;
            var axle = hitch - pull.normalized * AvatarProps.CartShaft;
            axle.y = Ground(axle, hitch.y);
            _axle = axle;
            var forward = hitch - axle;
            _cart.SetPositionAndRotation(axle, Quaternion.LookRotation(forward.sqrMagnitude > 1e-6f ? forward : Root.forward, Vector3.up));
            // Each wheel by its own world travel since the last frame (the root, and the cart with it, moved before this).
            if (!fresh)
            {
                _leftAngle += Vector3.Dot(_leftWheel.position - _leftWas, _cart.forward) / AvatarProps.WheelRadius * Mathf.Rad2Deg;
                _rightAngle += Vector3.Dot(_rightWheel.position - _rightWas, _cart.forward) / AvatarProps.WheelRadius * Mathf.Rad2Deg;
            }

            _leftWas = _leftWheel.position;
            _rightWas = _rightWheel.position;

            _leftWheel.localRotation = Quaternion.Euler(_leftAngle, 0f, 0f);
            _rightWheel.localRotation = Quaternion.Euler(_rightAngle, 0f, 0f);

            // 임원: seated, rocks back on acceleration, laughs; right hand on the rod, left on the belly.
            _nobleLean.Step(Mathf.Clamp(-2.4f * m.Accel, -10f, 10f), dt, 1.3f, 0.3f);
            _nobleRoll.Step(Mathf.Clamp(0.05f * m.Turn * Mathf.Min(m.Speed, 3f), -8f, 8f), dt, 1.2f, 0.3f);
            _noble.ExtraLean = _nobleLean.X;
            _noble.ExtraRoll = _nobleRoll.X;
            _noble.HeadPitch = -6f + 4f * Mathf.Sin(m.Time * 9f);
            _noble.Arms[1] = new ArmGoal { Hold = ArmHold.Root, Target = new Vector3(0.22f, 0.32f, 0.32f), Pole = new Vector3(1f, -0.6f, -0.2f) };
            _noble.Arms[0] = new ArmGoal { Hold = ArmHold.Spine, Target = new Vector3(-0.04f, 0.2f, 0.3f), Pole = new Vector3(-1f, -0.4f, 0.2f) };
            _noble.Sit(new Vector3(-0.16f, -0.32f, 0.44f), new Vector3(0.16f, -0.32f, 0.44f), m.Time,
                0.008f * Mathf.Abs(Mathf.Sin(_leftAngle * Mathf.Deg2Rad * 4f)) * m.Move);

            // Rod over the pullers to just in front of the 관리자; the tip flexes, the bundle swings on its line.
            _grip = _noble.HandWorld(1);
            var overseerInCart = AvatarProps.CartShaft + Hitch + OverseerAt.z;
            var tipRest = _cart.TransformPoint(new Vector3(OverseerAt.x, 2.45f, overseerInCart + 0.6f));
            _flex.Step(-0.06f * Acceleration(m), dt, 1.6f, 0.22f);
            _tip = tipRest + _flex.X;
            if (fresh)
            {
                _line.Reset(_tip, Vector3.down);
                _lash.Reset(_handleTip, (_handleTip - _handleBase).normalized);
            }

            _line.Step(_tip, null, dt);
            Hang(_bundle, _line);
            _lash.Step(_handleTip, null, dt);

            // Tow ropes from each puller's hands to the shaft tips.
            for (var i = 0; i < 2; i++)
            {
                var puller = i == 0 ? _left : _right;
                var rope = i == 0 ? _towLeft : _towRight;
                var hands = (puller.HandWorld(0) + puller.HandWorld(1)) / 2f;
                var shaft = _cart.TransformPoint(new Vector3(i == 0 ? -0.45f : 0.45f, 0.55f, AvatarProps.CartShaft));
                if (fresh) rope.Reset(hands, shaft - hands, shaft);
                rope.Step(hands, shaft, dt);
            }
        }

        private static float Ground(Vector3 at, float fallback)
        {
            if (Physics.Raycast(new Vector3(at.x, fallback + 1.5f, at.z), Vector3.down, out var hit, 3.5f,
                    Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore) && hit.normal.y > 0.7f)
                return hit.point.y;
            return fallback;
        }

        protected override void DrawLines()
        {
            var up = Root.InverseTransformDirection(Vector3.up);
            AvatarProps.Rod(Scratch, Local(_grip), Local(_tip), up * 0.35f, 10);
            Lines.Tube(Scratch, Scratch.Count, 0.022f, 0.007f, AvatarProps.Bamboo);
            Tube(_line, 0.004f, 0.004f, AvatarProps.Line);
            Tube(_towLeft, 0.017f, 0.017f, AvatarProps.RopeColor);
            Tube(_towRight, 0.017f, 0.017f, AvatarProps.RopeColor);
            Scratch.Clear();
            Scratch.Add(Local(_handleBase));
            Scratch.Add(Local(_handleTip));
            Lines.Tube(Scratch, 2, 0.02f, 0.016f, AvatarProps.Leather);
            Tube(_lash, 0.011f, 0.003f, AvatarProps.Leather);
        }
    }
}
