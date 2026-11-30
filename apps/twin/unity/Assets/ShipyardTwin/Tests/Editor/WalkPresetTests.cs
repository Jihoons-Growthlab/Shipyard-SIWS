using System.Linq;
using NUnit.Framework;
using UnityEngine;

namespace ShipyardTwin.Tests
{
    /// <summary>
    /// Walk presets (사원 / 관리자 / 임원) driven the way the rig drives them: the root is moved along a path and the view
    /// poses from the actual displacement. Checks planted feet and knees, arm-leg opposition, props reacting and settling,
    /// wheel roll, the preset switch keeping the root, and the mobile budget.
    /// </summary>
    public sealed class WalkPresetTests
    {
        private const float Dt = 1f / 60f;
        private WalkWorkerView _view;

        [SetUp]
        public void Create() => _view = new WalkWorkerView(new ShipPalette(null));

        [TearDown]
        public void Release() => _view.Dispose();

        /// <summary>Moves the root straight along +z at <paramref name="speed"/>, calling <paramref name="frame"/> each step.</summary>
        private Vector3 Drive(Vector3 feet, float speed, float seconds, System.Action<int> frame = null, float yaw = 0f)
        {
            var forward = Quaternion.Euler(0f, yaw, 0f) * Vector3.forward;
            var steps = Mathf.RoundToInt(seconds / Dt);
            for (var i = 0; i < steps; i++)
            {
                feet += forward * (speed * Dt);
                _view.Update(feet, yaw, Dt);
                frame?.Invoke(i);
            }

            return feet;
        }

        [TestCase(1.8f)]
        [TestCase(3.8f)]
        public void Staff_PlantedFootDoesNotSlideAndArmsSwingAgainstLegs(float speed)
        {
            _view.Show(WalkAvatar.Worker);
            var feet = Drive(Vector3.zero, speed, 1.2f);   // let the measured speed settle
            var figure = _view.Preset.Figures[0];
            var root = figure.Root;
            var previous = new Vector3?[2];
            float maxSlip = 0f, contacts = 0f, opposed = 0f, swings = 0f;
            Drive(feet, speed, 3f, _ =>
            {
                for (var i = 0; i < 2; i++)
                {
                    var sole = root.TransformPoint(figure.SolePoint(i));
                    var onGround = figure.SolePoint(i).y < 0.004f;
                    if (onGround && previous[i].HasValue)
                    {
                        var slip = new Vector2(sole.x - previous[i].Value.x, sole.z - previous[i].Value.z).magnitude / Dt;
                        maxSlip = Mathf.Max(maxSlip, slip);
                        contacts++;
                    }

                    previous[i] = onGround ? sole : (Vector3?)null;
                }

                var legs = figure.SolePoint(0).z - figure.SolePoint(1).z;
                var arms = root.InverseTransformPoint(figure.HandWorld(1)).z - root.InverseTransformPoint(figure.HandWorld(0)).z;
                if (Mathf.Abs(legs) > 0.1f && Mathf.Abs(arms) > 0.03f)
                {
                    swings++;
                    if (Mathf.Sign(legs) == Mathf.Sign(arms)) opposed++;
                }
            });
            Assert.Greater(contacts, 30f, "Feet touch the ground.");
            Assert.Less(maxSlip, 0.12f * speed, "A planted foot stays put while the body moves at " + speed + " m/s.");
            Assert.Greater(swings, 30f);
            Assert.Greater(opposed / swings, 0.9f, "Left foot forward with the right hand forward.");
            Assert.That(_view.Motion.Speed, Is.EqualTo(speed).Within(0.05f), "The animation reads the actual speed.");
            Assert.AreEqual(speed > 3f ? 1f : 0f, _view.Motion.Run, 0.05f, "Walk below, run above the blend range.");
        }

        [Test]
        public void Manager_CarrierKneesStayOnTheGroundAndTheCoinSwingsThenSettles()
        {
            _view.Show(WalkAvatar.Steward);
            var preset = (ManagerRidePreset)_view.Preset;
            var carrier = preset.Figures[0];
            Assert.IsTrue(carrier.Crawling);
            var feet = Drive(Vector3.zero, 1.8f, 1.2f);
            var previous = new Vector3?[2];
            float maxSlip = 0f, contacts = 0f, lowest = 1f;
            feet = Drive(feet, 1.8f, 2.5f, _ =>
            {
                for (var i = 0; i < 2; i++)
                {
                    var knee = carrier.KneePoint(i);
                    lowest = Mathf.Min(lowest, knee.y);
                    var world = carrier.Root.TransformPoint(knee);
                    var onGround = knee.y < 0.06f;
                    if (onGround && previous[i].HasValue)
                    {
                        maxSlip = Mathf.Max(maxSlip, new Vector2(world.x - previous[i].Value.x, world.z - previous[i].Value.z).magnitude / Dt);
                        contacts++;
                    }

                    previous[i] = onGround ? world : (Vector3?)null;
                }
            });
            Assert.Greater(contacts, 20f);
            Assert.Less(maxSlip, 0.35f, "A stance knee stays on its ground point.");
            Assert.GreaterOrEqual(lowest, 0.05f, "Knees never sink into the ground.");

            // Braking: the coin swings forward of the rod tip, then comes to rest.
            var swing = 0f;
            var coin = preset.Coin;
            var hangX = 0f;
            Drive(feet, 0f, 0.6f, _ =>
            {
                var tip = preset.Line.Points[0];
                swing = Mathf.Max(swing, Vector3.Dot(coin.position - tip, Vector3.forward));
                hangX = coin.position.x;
            });
            Assert.Greater(swing, 0.08f, "The coin swings on with the braking.");
            Drive(feet, 0f, 8f);
            Assert.Less(preset.Line.EndSpeed, 0.05f, "The line settles when the rider stands still.");
            Assert.IsFalse(float.IsNaN(hangX));
        }

        [Test]
        public void Executive_WheelsRollByDistanceAndPullersKeepPaceOutOfStep()
        {
            _view.Show(WalkAvatar.Master);
            var preset = (ExecutiveCartPreset)_view.Preset;
            var feet = Drive(Vector3.zero, 2f, 1f);
            var left = preset.LeftWheelAngle;
            var cart = preset.Cart.position;
            Drive(feet, 2f, 3f);
            var travelled = Vector3.Distance(cart, preset.Cart.position);
            Assert.That(travelled, Is.EqualTo(6f).Within(0.05f), "The cart follows its pullers at their speed.");
            Assert.That(preset.LeftWheelAngle - left, Is.EqualTo(travelled / AvatarProps.WheelRadius * Mathf.Rad2Deg).Within(2f),
                "Wheel turn = distance / radius.");
            Assert.That(preset.RightWheelAngle, Is.EqualTo(preset.LeftWheelAngle).Within(2f), "Straight: both wheels alike.");
            var pullers = preset.Figures.Take(2).ToArray();
            Assert.AreNotEqual(pullers[0].Phase, pullers[1].Phase, "The two pullers step out of phase.");
            var overseer = preset.Figures[2];
            var bundle = overseer.Root.InverseTransformPoint(preset.Bundle.position);
            Assert.That(bundle.z, Is.InRange(0.1f, 1.6f), "The money hangs in front of the 관리자.");
            Assert.That(bundle.y, Is.InRange(1.0f, 2.2f));

            // Turning: the cart swings in behind and the outer wheel rolls further.
            var l0 = preset.LeftWheelAngle;
            var r0 = preset.RightWheelAngle;
            var yaw = 0f;
            var position = _view.Preset.Root.position;
            var spec = WalkPresetSpec.For(WalkAvatar.Master);
            Assert.That(spec.TurnRateAt(2f), Is.LessThan(40f), "At walking speed the cart turns on a wide circle.");
            for (var i = 0; i < 360; i++)
            {
                yaw += spec.TurnRateAt(2f) * Dt;
                position += Quaternion.Euler(0f, yaw, 0f) * Vector3.forward * (2f * Dt);
                _view.Update(position, yaw, Dt);
            }

            Assert.Greater(preset.LeftWheelAngle - l0, preset.RightWheelAngle - r0, "Right turn: the left wheel is outside.");
            // Steady trailer on the circle: the axle runs inside the hitch's circle, angled by asin(L / Rhitch) plus the
            // hitch's own offset behind the pullers.
            var radius = 2f / (spec.TurnRateAt(2f) * Mathf.Deg2Rad);
            var hitchRadius = Mathf.Sqrt(radius * radius + 0.55f * 0.55f);
            var expected = Mathf.Asin(AvatarProps.CartShaft / hitchRadius) * Mathf.Rad2Deg + Mathf.Atan2(0.55f, radius) * Mathf.Rad2Deg;
            Assert.That(Vector3.Angle(preset.Cart.forward, Quaternion.Euler(0f, yaw, 0f) * Vector3.forward), Is.EqualTo(expected).Within(5f),
                "The cart trails into the turn like a towed trailer.");
        }

        [Test]
        public void SwitchingPresetKeepsTheRootAndStartsPropsAtRest()
        {
            _view.Show(WalkAvatar.Worker);
            var feet = Drive(new Vector3(10f, 2f, 5f), 3f, 1f, yaw: 40f);
            var root = GameObject.Find(WalkWorkerView.BodyRootName).transform;
            var position = root.position;
            var rotation = root.rotation;
            foreach (var avatar in new[] { WalkAvatar.Master, WalkAvatar.Steward, WalkAvatar.Worker, WalkAvatar.Master })
            {
                _view.Show(avatar);
                Assert.AreEqual(avatar, _view.Avatar);
                Assert.That(Vector3.Distance(position, root.position), Is.LessThan(1e-4f), avatar.ToString());
                Assert.That(Quaternion.Angle(rotation, root.rotation), Is.LessThan(0.01f), avatar.ToString());
                Assert.IsTrue(root.Find(avatar.ToString()).gameObject.activeSelf);
                Assert.AreEqual(1, root.Cast<Transform>().Count(t => t.gameObject.activeSelf), "Only the chosen preset shows.");
            }

            var preset = (ExecutiveCartPreset)_view.Preset;
            var before = preset.Bundle.position;
            _view.Update(feet, 40f, Dt);
            Assert.Less(Vector3.Distance(before, preset.Bundle.position), 0.05f, "No jump of the hanging props on a switch.");
        }

        [Test]
        public void PresetsStayWithinTheMobileBudget()
        {
            foreach (var avatar in new[] { WalkAvatar.Worker, WalkAvatar.Steward, WalkAvatar.Master }) _view.Show(avatar);
            var root = GameObject.Find(WalkWorkerView.BodyRootName);
            var renderers = root.GetComponentsInChildren<MeshRenderer>(true);
            Assert.AreEqual(_view.RendererCount, renderers.Length);
            Assert.Less(renderers.Length, 140, "All three presets together.");
            var master = root.transform.Find(nameof(WalkAvatar.Master)).GetComponentsInChildren<MeshRenderer>(true).Length;
            Assert.Less(master, 80, "The largest preset.");
            Assert.IsTrue(renderers.All(r => r.sharedMaterial == _view.Kit.Material), "One material for everything.");
            Assert.LessOrEqual(_view.Kit.ColourCount, 256, "Colours fit the 16×16 palette texture.");
            Assert.IsEmpty(root.GetComponentsInChildren<Collider>(true));
            Assert.IsEmpty(root.GetComponentsInChildren<Rigidbody>(true), "No physics bodies: props are simulated in code.");
            Assert.IsTrue(root.GetComponentsInChildren<Transform>(true).All(t => t.gameObject.layer == AvatarKit.IgnoreRaycastLayer));
            var vertices = root.GetComponentsInChildren<MeshFilter>(true).Sum(f => f.sharedMesh.vertexCount);
            Assert.Less(vertices, 60000);
        }

        [Test]
        public void PresetSpecsFrameBiggerPresetsFurtherAndSteerTheVehicles()
        {
            var staff = WalkPresetSpec.For(WalkAvatar.Worker);
            var manager = WalkPresetSpec.For(WalkAvatar.Steward);
            var executive = WalkPresetSpec.For(WalkAvatar.Master);
            Assert.AreEqual(1.15f, staff.CameraHeight, "The 사원 keeps the walk's original framing.");
            Assert.AreEqual(1f, staff.CameraScale);
            Assert.IsFalse(staff.Steered);
            Assert.IsTrue(manager.Steered && executive.Steered);
            Assert.Greater(executive.CameraScale, manager.CameraScale);
            Assert.Greater(executive.BodyRadius, manager.BodyRadius);
            Assert.Greater(executive.BodyTail, 2f, "The cart is probed behind the pullers.");
        }

        [Test]
        public void WalkSpeeds_KeysWalkShiftSprintsJoystickRunsAtItsEdge()
        {
            Assert.AreEqual(1.8f, WalkGait.WalkSpeed);
            Assert.AreEqual(0f, WalkGait.StickSpeed(0f));
            Assert.That(WalkGait.StickSpeed(0.375f), Is.EqualTo(0.9f).Within(1e-4f), "A small push walks slowly.");
            Assert.That(WalkGait.StickSpeed(0.75f), Is.EqualTo(WalkGait.WalkSpeed).Within(1e-4f));
            Assert.That(WalkGait.StickSpeed(1f), Is.EqualTo(WalkGait.RunSpeed).Within(1e-4f), "Pushed to the edge: run.");
            Assert.Greater(WalkGait.SprintSpeed, WalkGait.RunSpeed);
            Assert.AreEqual(1f, Locomotion.RunShare(WalkGait.RunSpeed), 1e-4f, "Running speed shows the run.");
            Assert.AreEqual(0f, Locomotion.RunShare(WalkGait.WalkSpeed), 1e-4f, "Walking speed shows the walk.");
        }

        [Test]
        public void RopeChain_HangsSettlesAndSurvivesLongFrames()
        {
            var rope = new RopeChain(6, 1f, 1.5f);
            rope.Reset(Vector3.zero, Vector3.right);
            for (var i = 0; i < 600; i++) rope.Step(Vector3.zero, null, Dt);
            Assert.That(rope.End.y, Is.EqualTo(-1f).Within(0.02f), "Hangs straight down under gravity.");
            Assert.Less(rope.EndSpeed, 0.02f);
            rope.Step(new Vector3(5f, 0f, 0f), null, 0.5f);   // a hitch: long frame and a big jump of the anchor
            Assert.IsFalse(float.IsNaN(rope.End.x));
            for (var i = 0; i < 5; i++) rope.Step(new Vector3(5f, 0f, 0f), null, Dt);
            Assert.That(Vector3.Distance(rope.Points[0], rope.End), Is.LessThan(1.05f), "Links recover their length within a few frames.");
        }
    }
}
