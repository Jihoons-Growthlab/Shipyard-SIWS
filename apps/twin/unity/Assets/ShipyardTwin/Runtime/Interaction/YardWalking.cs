using UnityEngine;

namespace ShipyardTwin
{
    /// <summary>Moves a ground-level camera across the visible yard's walkable surfaces.</summary>
    internal sealed class YardWalking
    {
        private const float BodyHeight = 1.82f;
        private const float Radius = 0.26f, StepUp = 0.45f, StepDown = 0.6f;
        private static readonly float[] SpawnRings = { 0f, 6f, 14f, 28f, 50f, 80f, 120f, 180f, 260f };

        /// <summary>
        /// Rings searched around a point the user picked (metres): the click itself or walkable ground close to it (a
        /// click on a dock wall, a crane leg or a small roof), never a far-away spot the user did not point at.
        /// </summary>
        internal static readonly float[] PickRings = { 0f, 1.5f, 3f, 5f, 8f, 13f, 20f };

        private Vector3 _feet;
        private float _yaw, _pitch;
        private float _bodyRadius = Radius, _tail;
        public Vector3 Feet => _feet;
        public float Yaw => _yaw;
        public float Pitch => _pitch;

        /// <summary>
        /// Starts near <paramref name="preferred"/> (up to 260 m away), else near <paramref name="fallback"/> (the dock):
        /// the 걸어보기 shortcut from the current map view and direct callers.
        /// </summary>
        public bool TryBegin(Vector3 preferred, Vector3 fallback, float heading)
        {
            // Geometry is built by scripts and may not have been published to Physics yet.
            Physics.SyncTransforms();
            var target = preferred;
            if (!TryFindSpawn(target, heading, SpawnRings, 16, out _feet))
            {
                target = fallback;
                if (!TryFindSpawn(target, heading, SpawnRings, 16, out _feet)) return false;
            }
            Face(target, heading);
            return true;
        }

        /// <summary>
        /// Starts at a picked point only: the same ground and clearance tests as <see cref="TryBegin"/>, searched within
        /// <see cref="PickRings"/>, and no fallback. False (nothing changes) when there is no room there.
        /// </summary>
        public bool TryBeginAt(Vector3 picked, float heading)
        {
            Physics.SyncTransforms();
            if (!TryFindStart(picked, heading, out var feet)) return false;
            _feet = feet;
            Face(picked, heading);
            return true;
        }

        /// <summary>
        /// Where a walk picked at <paramref name="near"/> would start (what the start picker previews): walkable yard
        /// ground with room for the body and a step in both axes, within <see cref="PickRings"/>.
        /// </summary>
        public static bool TryFindStart(Vector3 near, float heading, out Vector3 ground) =>
            TryFindSpawn(near, heading, PickRings, 8, out ground);

        private void Face(Vector3 target, float heading)
        {
            var toward = new Vector2(target.x - _feet.x, target.z - _feet.z);
            _yaw = toward.sqrMagnitude > 1f ? Mathf.Atan2(toward.x, toward.y) * Mathf.Rad2Deg : heading;
            _pitch = 18f;
        }

        /// <summary>
        /// Collision body of the shown preset: radius, and a second probe <paramref name="tail"/> metres behind the feet
        /// along the body heading (the 임원's cart). The spawn search keeps the person-sized body.
        /// </summary>
        public void SetBody(float radius, float tail)
        {
            _bodyRadius = Mathf.Max(0.1f, radius);
            _tail = Mathf.Max(0f, tail);
        }

        public float Move(Vector2 input, float speed, float seconds, float bodyYaw = 0f)
        {
            if (input.sqrMagnitude <= 1e-6f || seconds <= 0f) return 0f;
            var before = _feet;
            // A larger preset chosen in a tight spot starts overlapping: move it with the person-sized body until it is free.
            var radius = _bodyRadius;
            var tail = _tail;
            if (radius > Radius && !HasRoom(_feet, radius, 0.12f, Vector3.zero))
            {
                radius = Radius;
                tail = 0f;
            }
            var back = Quaternion.Euler(0f, bodyYaw, 0f) * Vector3.back;
            if (tail > 0f && !HasRoom(_feet, radius, StepUp, back * tail)) tail = 0f;
            var distance = speed * Mathf.Min(seconds, 0.05f);
            var offset = Quaternion.Euler(0f, _yaw, 0f) * new Vector3(input.x, 0f, input.y) * distance;
            var steps = Mathf.CeilToInt(offset.magnitude / Radius);
            var step = offset / steps;
            for (var i = 0; i < steps; i++)
            {
                if (TryStep(step, radius, back * tail)) continue;
                // Slide along a wall when approaching it diagonally.
                if (step.x != 0f) TryStep(new Vector3(step.x, 0f, 0f), radius, back * tail);
                if (step.z != 0f) TryStep(new Vector3(0f, 0f, step.z), radius, back * tail);
            }
            return new Vector2(_feet.x - before.x, _feet.z - before.z).magnitude;
        }

        public void Look(Vector2 pixels, float degreesPerPixel)
        {
            _yaw += pixels.x * degreesPerPixel;
            _pitch = Mathf.Clamp(_pitch - pixels.y * degreesPerPixel, -5f, 65f);
        }

        private bool TryStep(Vector3 offset, float radius, Vector3 tail)
        {
            if (!FindStep(_feet, offset, radius, out var ground)) return false;
            if (tail != Vector3.zero && !HasRoom(ground, radius, StepUp, tail)) return false;
            _feet = ground;
            return true;
        }

        private static bool FindStep(Vector3 feet, Vector3 offset, out Vector3 ground) => FindStep(feet, offset, Radius, out ground);

        private static bool FindStep(Vector3 feet, Vector3 offset, float radius, out Vector3 ground)
        {
            var candidate = feet + offset;
            return TryGround(candidate + Vector3.up * StepUp, StepUp + StepDown, out ground) &&
                   !Physics.CapsuleCast(LowerBody(feet, StepUp, radius), UpperBody(feet, radius), radius, offset.normalized,
                       offset.magnitude, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore) &&
                   HasRoom(ground, radius, 0.12f, Vector3.zero);
        }

        private static bool TryFindSpawn(Vector3 near, float heading, float[] rings, int around, out Vector3 ground)
        {
            var origin = new Vector3(near.x, YardLayout.QuayLevel + 155f, near.z);
            foreach (var radius in rings)
            {
                var directions = radius == 0f ? 1 : around;
                for (var i = 0; i < directions; i++)
                {
                    var offset = Quaternion.Euler(0f, heading + 180f + i * 360f / directions, 0f) * Vector3.forward * radius;
                    if (TryGround(origin + offset, 162f, out ground) && HasRoom(ground) && HasWalkingSpace(ground, heading))
                        return true;
                }
            }
            ground = default;
            return false;
        }

        private static bool HasWalkingSpace(Vector3 ground, float heading)
        {
            const float clearDistance = 1.25f;
            var rotation = Quaternion.Euler(0f, heading, 0f);
            var forward = rotation * Vector3.forward * clearDistance;
            var right = rotation * Vector3.right * clearDistance;
            return (FindStep(ground, forward, out _) || FindStep(ground, -forward, out _)) &&
                   (FindStep(ground, right, out _) || FindStep(ground, -right, out _));
        }

        private static bool TryGround(Vector3 origin, float distance, out Vector3 ground)
        {
            ground = default;
            if (!Physics.Raycast(origin, Vector3.down, out var hit, distance, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore) ||
                hit.normal.y < 0.72f || hit.point.y < YardLayout.SeaLevel + 0.5f ||
                !hit.collider.TryGetComponent<YardWalkSurface>(out _)) return false;
            ground = hit.point;
            return true;
        }

        private static bool HasRoom(Vector3 feet) => HasRoom(feet, Radius, 0.12f, Vector3.zero);

        /// <summary>No collider in the body capsule standing at <paramref name="feet"/> + <paramref name="offset"/>.</summary>
        private static bool HasRoom(Vector3 feet, float radius, float clearance, Vector3 offset)
        {
            var at = feet + offset;
            return !Physics.CheckCapsule(LowerBody(at, clearance, radius), UpperBody(at, radius), radius,
                Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore);
        }

        private static Vector3 LowerBody(Vector3 feet, float clearance, float radius = Radius) => feet + Vector3.up * (radius + clearance);
        private static Vector3 UpperBody(Vector3 feet, float radius = Radius) => feet + Vector3.up * Mathf.Max(BodyHeight - radius, radius + 0.6f);
    }
}
