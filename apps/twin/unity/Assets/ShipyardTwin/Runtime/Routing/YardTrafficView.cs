using System;
using System.Collections.Generic;
using System.Linq;
using GrowthLab.Core;
using UnityEngine;

namespace ShipyardTwin
{
    public enum TrafficCamera { Overview, Route, Follow, Free }

    /// <summary>
    /// Yard shuttle traffic and route guidance in 3D on one <see cref="SimulationClock"/>: every bus of the ERP trips
    /// (<see cref="ShuttleSimulation"/>; heading eased, wheels turning with the simulated speed, standing still at
    /// stops), the traveller of a started route option (<see cref="NavigationState"/>: walks the path, waits at the
    /// stop, rides inside its bus, walks on), the travelled part of the route greyed out with chevrons flowing along
    /// the rest, and the camera modes (whole yard, whole route, follow, free). Positions come from the clock alone, so
    /// seeking or changing speed shows the same state the portal map shows at that minute.
    /// </summary>
    public sealed class YardTrafficView : MonoBehaviour, ICoreConsumer
    {
        public static YardTrafficView Active { get; private set; }

        public SimulationClock Clock { get; } = new SimulationClock();
        public TrafficCamera CameraMode { get; private set; } = TrafficCamera.Free;
        public RouteResult GuideResult { get; private set; }
        public RouteOptionRow Guide { get; private set; }
        public NavigationPoint Navigation { get; private set; }
        public event Action CameraChanged;

        private ShipPalette _palette;
        private readonly Dictionary<string, Bus> _buses = new Dictionary<string, Bus>();
        private Transform _root, _busRoot, _walker, _walkerBody, _progress, _flow;
        private MeshFilter _progressMesh, _flowMesh;
        private float _progressDone = -1f, _bob;
        private ShuttleSimulation _fleet;

        private sealed class Bus
        {
            public Transform Root, Body;
            public Transform[] Wheels;
            public float Heading, Spin;
            public HoverTarget Target;
            public VehicleState State;
        }

        public const string SimArgument = "-shipyard-sim", RateArgument = "-shipyard-sim-rate", FramesArgument = "-shipyard-frames";

        public void Construct(CoreContext context)
        {
            if (_palette != null || !context.Services.TryGet(out _palette)) return;
            Active = this;
            _root = new GameObject("Traffic").transform;
            _root.SetParent(transform, false);
            _busRoot = new GameObject("Shuttles").transform;
            _busRoot.SetParent(_root, false);
            // Command line for screenshots and checks: simulation time and speed, a frame sequence.
            var args = Environment.GetCommandLineArgs();
            string Arg(string name, int k = 1) { var i = Array.IndexOf(args, name); return i >= 0 && i + k < args.Length ? args[i + k] : null; }
            if (Arg(SimArgument) is string at && TimeSpan.TryParse(at, out var time)) Clock.Seek(time.TotalMinutes);
            if (Arg(RateArgument) is string rate && double.TryParse(rate, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var r)) Clock.SetRate(r);
            if (Arg(FramesArgument) is string dir && int.TryParse(Arg(FramesArgument, 2), out var count) &&
                float.TryParse(Arg(FramesArgument, 3), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var every))
                StartCoroutine(Frames(dir, count, every));
        }

        private System.Collections.IEnumerator Frames(string dir, int count, float every)
        {
            System.IO.Directory.CreateDirectory(dir);
            yield return new WaitForSecondsRealtime(12f);   // yard built, ERP or snapshot data in, guidance started
            for (var i = 0; i < count; i++)
            {
                ScreenCapture.CaptureScreenshot(System.IO.Path.Combine(dir, "f" + i.ToString("0000") + ".png"));
                yield return new WaitForSecondsRealtime(every);
            }

            Application.Quit();
        }

        private void OnDestroy()
        {
            if (Active == this) Active = null;
        }

        private Material Paint(string hex) => YardSpatialView.Active != null ? YardSpatialView.Active.ColourMaterial(hex) : _palette.Get("fitting");

        // ------------------------------------------------------------------ guidance

        public void StartGuide(RouteResult result, RouteOptionRow option)
        {
            GuideResult = result;
            Guide = option;
            _progressDone = -1f;
            Clock.Seek(option.t0);
            if (Math.Abs(Clock.Rate - 1) < 1e-9) Clock.SetRate(10);
            Clock.Play();
            SetCamera(TrafficCamera.Follow);
        }

        public void EndGuide()
        {
            if (Guide == null) return;   // nothing to end (also keeps a bus being followed)
            Guide = null;
            GuideResult = null;
            if (_walker != null) _walker.gameObject.SetActive(false);
            if (_progress != null) _progress.gameObject.SetActive(false);
            if (CameraMode == TrafficCamera.Follow) SetCamera(TrafficCamera.Route);
        }

        /// <summary>Records the camera mode without moving the camera (the finder's own map view counts as overview).</summary>
        public void SetCameraMode(TrafficCamera mode)
        {
            CameraMode = mode;
            if (mode != TrafficCamera.Follow) _followBus = null;
            CameraChanged?.Invoke();
        }

        private string _followBus;
        public bool FollowingBus => _followBus != null;

        /// <summary>Follows one shuttle (bus card 추적) until another camera mode is chosen.</summary>
        public void FollowBus(string id)
        {
            _followBus = id;
            CameraMode = TrafficCamera.Follow;
            CameraChanged?.Invoke();
        }

        public void SetCamera(TrafficCamera mode)
        {
            if (mode != TrafficCamera.Follow) _followBus = null;
            CameraMode = mode;
            var rig = FindFirstObjectByType<OrbitCameraRig>();
            if (rig != null)
            {
                if (mode == TrafficCamera.Overview) rig.SetView("overview");
                if (mode == TrafficCamera.Route) YardSpatialView.Active?.FocusPlan();
            }

            CameraChanged?.Invoke();
        }

        // ------------------------------------------------------------------ frame

        private void Update()
        {
            var source = YardSpatialView.Active?.Source;
            if (_palette == null || source == null) return;
            Clock.Tick(Time.unscaledDeltaTime);
            if (!ReferenceEquals(_fleet, source.Fleet))
            {
                _fleet = source.Fleet;
                foreach (var bus in _buses.Values) Destroy(bus.Root.gameObject);
                _buses.Clear();
            }

            var t = Clock.Minutes;
            var dt = Time.unscaledDeltaTime;
            foreach (var id in _fleet.Vehicles) UpdateBus(id, t, dt);
            if (Guide != null) UpdateGuide(t, dt);
            else UpdateFlow(null, false);   // a found route shows walk and bus icons instead of flowing arrows
            if (Guide == null && CameraMode == TrafficCamera.Follow && _followBus != null && _buses.TryGetValue(_followBus, out var followed))
                FindFirstObjectByType<OrbitCameraRig>()?.Focus(new Bounds(followed.Root.position, new Vector3(130f, 20f, 130f)));
        }

        /// <summary>Shows or hides the shuttle buses (route finder toggle); they keep moving with the clock.</summary>
        public bool BusesVisible
        {
            get => _busRoot == null || _busRoot.gameObject.activeSelf;
            set { if (_busRoot != null) _busRoot.gameObject.SetActive(value); }
        }

        /// <summary>Every shown bus: ID, world position and its simulated state (screen markers follow these).</summary>
        public IEnumerable<(string Id, Vector3 World, float Heading, VehicleState State)> Buses =>
            _buses.Where(b => b.Value.Root.gameObject.activeInHierarchy)
                .Select(b => (b.Key, b.Value.Root.position, b.Value.Heading, b.Value.State));

        public ShuttleVehicleRow Vehicle(string id) => _fleet?.Vehicle(id);

        private void UpdateBus(string id, double t, float dt)
        {
            var state = _fleet.State(id, t);
            if (!_buses.TryGetValue(id, out var bus))
            {
                if (!state.HasPosition) return;
                bus = _buses[id] = BuildBus(id, _fleet.Route(_fleet.Vehicle(id).route)?.color);
            }

            bus.State = state;
            bus.Root.gameObject.SetActive(state.HasPosition);
            if (!state.HasPosition) return;
            var position = ShipCoordinates.YardToUnity((float)state.X, (float)state.Y, YardLayout.QuayLevel);
            var jump = Vector3.Distance(bus.Root.position, position) > 60f;
            // Position straight from the simulation; heading eased so the bus turns instead of snapping at stops.
            bus.Heading = jump ? (float)state.Heading : Mathf.LerpAngle(bus.Heading, (float)state.Heading, 1f - Mathf.Exp(-dt * 5f));
            bus.Root.SetPositionAndRotation(position, ShipCoordinates.HeadingToUnity(bus.Heading));
            // Wheels turn with the simulated speed (km/h → m/s, 0.5 m radius, clock rate) and stop when the bus stops.
            bus.Spin = (bus.Spin + (float)(state.Speed / 3.6 * Clock.Rate) * (Clock.Playing ? dt : 0f) / 0.5f * Mathf.Rad2Deg) % 360f;
            foreach (var wheel in bus.Wheels) wheel.localRotation = Quaternion.Euler(0f, 0f, -bus.Spin) * Quaternion.Euler(90f, 0f, 0f);
            // A slight nose dip while braking into a stop, a lift while pulling away.
            var pitch = state.State == "정류장 접근" ? 1.2f : state.State == "출발" ? -1f : 0f;
            bus.Body.localRotation = Quaternion.Slerp(bus.Body.localRotation, Quaternion.Euler(0f, 0f, -pitch), 1f - Mathf.Exp(-dt * 4f));
            if (Time.frameCount % 30 == 0 && bus.Target != null)
                bus.Target.Detail = state.State + (state.NextStop != null ? " · 다음 정류장 " + StopName(state.NextStop) : string.Empty);
        }

        private string StopName(string id) => YardSpatialView.Active?.Source?.Shuttle.stops.FirstOrDefault(s => s.id == id)?.name ?? id;

        private Bus BuildBus(string id, string colour)
        {
            var vehicle = _fleet.Vehicle(id);
            var root = new GameObject("Shuttle " + id).transform;
            root.SetParent(_busRoot, false);
            var body = new GameObject("Body").transform;
            body.SetParent(root, false);
            var length = vehicle.vehicle_type == "대형 버스" ? 12f : vehicle.vehicle_type == "소형 셔틀" ? 7f : 9f;
            void Box(string paint, Vector3 size, Vector3 at, Material material = null) =>
                MetricBox.Create(paint, body, size, material ? material : _palette.Get(paint)).transform.localPosition = at;
            Box("superstructure", new Vector3(length, 2.6f, 2.5f), new Vector3(0f, 1.75f, 0f));
            Box("stripe", new Vector3(length + .04f, .25f, 2.54f), new Vector3(0f, 1.05f, 0f), Paint(colour));
            Box("glass", new Vector3(length - 1.8f, .95f, 2.53f), new Vector3(-.3f, 2.3f, 0f));
            Box("glass", new Vector3(.05f, 1.4f, 2.2f), new Vector3(length / 2f + .01f, 2.2f, 0f));
            Box("sign", new Vector3(.06f, .3f, 1.5f), new Vector3(length / 2f + .03f, 2.85f, 0f), Paint(colour));
            Box("crane_dark", new Vector3(length + .1f, .3f, 2.5f), new Vector3(0f, .55f, 0f));
            var wheels = new List<Transform>();
            foreach (var x in new[] { length / 2f - 1.8f, -length / 2f + 2.1f })
            {
                foreach (var z in new[] { -1.15f, 1.15f })
                {
                    var wheel = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
                    Destroy(wheel.GetComponent<Collider>());
                    wheel.name = "Wheel";
                    wheel.GetComponent<MeshRenderer>().sharedMaterial = _palette.Get("crane_dark");
                    wheel.transform.SetParent(root, false);
                    wheel.transform.localPosition = new Vector3(x, .5f, z);
                    wheel.transform.localScale = new Vector3(1f, .15f, 1f);
                    wheels.Add(wheel.transform);
                }
            }

            var collider = root.gameObject.AddComponent<BoxCollider>();
            collider.center = new Vector3(0f, 1.6f, 0f);
            collider.size = new Vector3(length, 3.2f, 2.6f);
            var target = HoverTarget.Attach(root.gameObject, "셔틀 버스", vehicle.name + " · " + vehicle.plate_no, vehicle.vehicle_type);
            target.Identify(TargetCategory.Prop, "shuttle-bus:" + id);
            return new Bus { Root = root, Body = body, Wheels = wheels.ToArray(), Target = target };
        }

        private void UpdateGuide(double t, float dt)
        {
            var nav = NavigationState.At(Guide, t, _fleet);
            Navigation = nav;
            if (_walker == null) BuildWalker();
            var riding = nav.Phase == "riding";
            _walker.gameObject.SetActive(!riding);
            if (!riding)
            {
                var target = ShipCoordinates.YardToUnity((float)nav.X, (float)nav.Y, YardLayout.QuayLevel);
                _walker.SetPositionAndRotation(target, Quaternion.Slerp(_walker.rotation, ShipCoordinates.HeadingToUnity((float)nav.Heading), 1f - Mathf.Exp(-dt * 8f)));
                var walking = nav.Phase == "walking" || nav.Phase == "alighting";
                _bob = walking && Clock.Playing ? _bob + dt * 9f : Mathf.MoveTowards(_bob, 0f, dt * 6f);
                _walkerBody.localPosition = new Vector3(0f, Mathf.Abs(Mathf.Sin(_bob)) * .25f, 0f);
            }

            foreach (var bus in _buses.Values)
            {
                var mine = Guide.legs.Any(l => l.kind == "ride" && l.vehicle != null && "Shuttle " + l.vehicle.id == bus.Root.name);
                bus.Root.localScale = mine && (riding || nav.Phase == "waiting") ? Vector3.one * 1.15f : Vector3.one;
            }

            UpdateProgress(t);
            UpdateFlow(Guide, true);
            if (CameraMode == TrafficCamera.Follow)
            {
                var at = ShipCoordinates.YardToUnity((float)nav.X, (float)nav.Y, YardLayout.QuayLevel);
                FindFirstObjectByType<OrbitCameraRig>()?.Focus(new Bounds(at, new Vector3(130f, 20f, 130f)));
            }
        }

        private void BuildWalker()
        {
            _walker = new GameObject("Traveller").transform;
            _walker.SetParent(_root, false);
            _walkerBody = new GameObject("Body").transform;
            _walkerBody.SetParent(_walker, false);
            var blue = Paint("#2b9be0");
            MetricBox.Create("Legs", _walkerBody, new Vector3(.5f, .9f, .45f), _palette.Get("crane_dark")).transform.localPosition = new Vector3(0f, .45f, 0f);
            MetricBox.Create("Body", _walkerBody, new Vector3(.6f, .8f, .55f), blue).transform.localPosition = new Vector3(0f, 1.3f, 0f);
            MetricBox.Create("Head", _walkerBody, new Vector3(.38f, .38f, .38f), _palette.Get("fitting")).transform.localPosition = new Vector3(0f, 1.95f, 0f);
            MetricBox.Create("Helmet", _walkerBody, new Vector3(.44f, .14f, .44f), _palette.Get("crane_yellow")).transform.localPosition = new Vector3(0f, 2.2f, 0f);
        }

        /// <summary>The travelled part of the route as a grey ribbon over the coloured one.</summary>
        private void UpdateProgress(double t)
        {
            var travelled = new List<Vector2>();
            foreach (var leg in Guide.legs)
            {
                var path = leg.Points();
                if (path.Length < 2 || t <= leg.t0) continue;
                var share = (float)Math.Min(1, (t - leg.t0) / Math.Max(1e-6, leg.t1 - leg.t0));
                travelled.AddRange(Slice(path, share));
            }

            var done = travelled.Count < 2 ? 0f : Enumerable.Range(1, travelled.Count - 1).Sum(i => Vector2.Distance(travelled[i - 1], travelled[i]));
            if (Mathf.Abs(done - _progressDone) < 3f) return;
            _progressDone = done;
            if (_progress == null)
            {
                _progress = new GameObject("Travelled").transform;
                _progress.SetParent(_root, false);
                _progressMesh = _progress.gameObject.AddComponent<MeshFilter>();
                _progress.gameObject.AddComponent<MeshRenderer>().sharedMaterial = Paint("#8ea2b0");
            }

            _progress.gameObject.SetActive(true);
            _progressMesh.sharedMesh = YardSpatialView.RibbonMesh(travelled, 7.4f, 0f, 0f, YardLayout.QuayLevel + .42f);
        }

        private static IEnumerable<Vector2> Slice(Vector2[] path, float share)
        {
            var total = 0f;
            for (var i = 1; i < path.Length; i++) total += Vector2.Distance(path[i - 1], path[i]);
            var left = total * share;
            yield return path[0];
            for (var i = 1; i < path.Length; i++)
            {
                var piece = Vector2.Distance(path[i - 1], path[i]);
                if (left <= piece) { yield return Vector2.Lerp(path[i - 1], path[i], piece > 0 ? left / piece : 0); yield break; }
                left -= piece;
                yield return path[i];
            }
        }

        /// <summary>Where the traveller is (world), while guiding: the screen marker of "현재 위치" follows it.</summary>
        public Vector3? TravellerWorld => Guide != null && _walker != null && _walker.gameObject.activeSelf ? _walker.position : (Vector3?)null;

        /// <summary>Chevrons every 24 m along the route (the part still ahead while guiding), drifting in the direction of travel.</summary>
        private void UpdateFlow(RouteOptionRow option, bool guiding)
        {
            if (option == null || (YardSpatialView.Active != null && YardSpatialView.Active.Revealing))
            {
                if (_flow != null) _flow.gameObject.SetActive(false);
                return;
            }

            if (_flow == null)
            {
                _flow = new GameObject("Flow").transform;
                _flow.SetParent(_root, false);
                _flowMesh = _flow.gameObject.AddComponent<MeshFilter>();
                _flow.gameObject.AddComponent<MeshRenderer>().sharedMaterial = Paint("#ffffff");
            }

            var k = YardSpatialView.Active != null ? YardSpatialView.Active.WidthScale : 1f;   // chevrons grow with the ribbons
            var spacing = 24f * k;
            var offset = Time.unscaledTime * 12f * k % spacing;
            var vertices = new List<Vector3>();
            var triangles = new List<int>();
            var t = Clock.Minutes;
            foreach (var leg in option.legs.Where(l => l.kind != "wait"))
            {
                var path = leg.Points();
                if (path.Length < 2 || (guiding && t >= leg.t1)) continue;
                var startShare = guiding && t > leg.t0 ? (float)((t - leg.t0) / Math.Max(1e-6, leg.t1 - leg.t0)) : 0f;
                var total = 0f;
                for (var i = 1; i < path.Length; i++) total += Vector2.Distance(path[i - 1], path[i]);
                for (var d = total * startShare + offset; d < total; d += spacing)
                {
                    var p = ShuttleSimulation.Along(path.SelectMany(v => new[] { (double)v.x, v.y }).ToArray(), d / total);
                    var a = (float)p.Heading * Mathf.Deg2Rad;
                    var along = new Vector2(Mathf.Cos(a), Mathf.Sin(a));
                    var across = new Vector2(-along.y, along.x);
                    var tip = new Vector2((float)p.X, (float)p.Y) + along * 1.6f * k;
                    var start = vertices.Count;
                    foreach (var q in new[] { tip, tip - (along * 3f - across * 2f) * k, tip - along * 2f * k, tip - (along * 3f + across * 2f) * k })
                        vertices.Add(ShipCoordinates.YardToUnity(q.x, q.y, YardLayout.QuayLevel + .5f));
                    triangles.AddRange(new[] { start, start + 2, start + 1, start, start + 3, start + 2 });
                }
            }

            var mesh = _flowMesh.sharedMesh != null ? _flowMesh.sharedMesh : (_flowMesh.sharedMesh = new Mesh { name = "Route flow" });
            mesh.Clear();
            mesh.SetVertices(vertices);
            mesh.SetTriangles(triangles, 0);
            mesh.RecalculateNormals();
            _flow.gameObject.SetActive(vertices.Count > 0);
        }
    }
}
