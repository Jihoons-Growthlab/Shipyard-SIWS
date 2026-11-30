using UnityEngine;

namespace ShipyardTwin
{
    /// <summary>Alternating footsteps driven by distance actually walked.</summary>
    internal sealed class WalkGait
    {
        /// <summary>Walking speed (keys, or the joystick pushed up to 3/4), m/s.</summary>
        public const float WalkSpeed = 1.8f;
        /// <summary>Running: the touch joystick pushed to its edge, m/s.</summary>
        public const float RunSpeed = 5f;
        /// <summary>Shift held with the keys, m/s.</summary>
        public const float SprintSpeed = 8f;
        private const float NormalSpeed = WalkSpeed;
        public float Phase { get; private set; }
        public float Weight { get; private set; }

        /// <summary>
        /// Speed for a touch joystick push of this size (0..1): walking up to 3/4 (slower with a small push), then
        /// easing into a run at the edge.
        /// </summary>
        public static float StickSpeed(float push)
        {
            push = Mathf.Clamp01(push);
            return push <= 0.75f ? WalkSpeed * push / 0.75f : Mathf.Lerp(WalkSpeed, RunSpeed, (push - 0.75f) / 0.25f);
        }

        public void Reset()
        {
            Phase = 0.38f;
            Weight = 0f;
        }

        /// <summary>Phases 0 and 0.5 are left and right foot contact. Returns true on a contact.</summary>
        public bool Advance(float distance, float seconds)
        {
            if (seconds <= 0f) return false;
            var speed = distance / seconds;
            var target = Mathf.Clamp01(speed / NormalSpeed);
            Weight = Mathf.MoveTowards(Weight, target, seconds * 6f);

            var walkStep = Mathf.Lerp(0.4f, 0.8f, target);
            var stepLength = Mathf.Lerp(walkStep, 2.15f, Mathf.InverseLerp(NormalSpeed, SprintSpeed, speed));
            var next = Phase + distance / (2f * stepLength);
            var contact = Mathf.FloorToInt(next * 2f) != Mathf.FloorToInt(Phase * 2f);
            Phase = Mathf.Repeat(next, 1f);
            return contact;
        }

    }
}
