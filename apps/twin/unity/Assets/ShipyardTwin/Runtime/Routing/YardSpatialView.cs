using System.Collections.Generic;
using System.Linq;
using GrowthLab.Core;
using UnityEngine;

namespace ShipyardTwin
{
    /// <summary>
    /// The ERP shared spatial data in 3D (docs/spatial-routing.md): a shelter at every shuttle stop (named, clickable,
    /// found by 통합검색), the ERP roads the twin scenery does not draw yet (data_source other than 트윈 도로, e.g. the
    /// south lines supplemented from the facility layout) and the route the finder shows: ride legs in the route colour,
    /// drives orange, walks as white dashes, with start and end pins. Paths are the ERP route response, so the portal
    /// map and the twin draw the same line. Everything sits on the quay level (yard (x, y) → Unity (x, 12, y)).
    /// </summary>
    public sealed class YardSpatialView : MonoBehaviour, ICoreConsumer
    {
        public const string StopPrefix = "shuttle-stop:";
        private const float RibbonLift = 0.35f;

        public static YardSpatialView Active { get; private set; }

        private ShipPalette _palette;
        private Transform _stops, _roads, _plan;
        private readonly Dictionary<string, Material> _colours = new Dictionary<string, Material>();

        public YardSpatialSource Source { get; private set; }

        public void Construct(CoreContext context)
        {
            if (_palette != null || !context.Services.TryGet(out _palette)) return;
            Active = this;
            Source = new YardSpatialSource();
            Source.LoadSnapshot();
            Source.Changed += Rebuild;
            Rebuild();
            if (context.Services.TryGet<YardDataSource>(out var yard))
            {
                // The ERP login of the yard data (desktop SHIPYARD_API_USER) may finish after start: read again then.
                yard.Changed += () =>
                {
                    if (yard.Status == YardDataStatus.Erp && !Source.Live) Source.Refresh();
                };
            }

            Source.Refresh();
        }

        private void OnDestroy()
        {
            if (Active == this) Active = null;
        }

        // ------------------------------------------------------------------ scene

        private Transform Group(ref Transform group, string name)
        {
            if (group != null) Destroy(group.gameObject);
            group = new GameObject(name).transform;
            group.SetParent(transform, false);
            return group;
        }

        private void Rebuild()
        {
            var spatial = Source.Spatial;
            var roads = Group(ref _roads, "ErpRoads");
            foreach (var link in spatial.links.Where(l => l.NotInScenery))
            {
                var points = link.Points();
                for (var i = 0; i + 1 < points.Length; i++) RoadPiece(roads, points[i], points[i + 1], link.width_m);
            }

            var stops = Group(ref _stops, "ShuttleStops");
            var shuttle = Source.Shuttle;
            foreach (var stop in shuttle.stops)
            {
                var serving = shuttle.routes.Where(r => r.stops.Contains(stop.id)).ToList();
                Shelter(stops, stop, serving, spatial.links);
            }
        }

        private void RoadPiece(Transform parent, Vector2 a, Vector2 b, float width)
        {
            var length = Vector2.Distance(a, b);
            if (length < 0.5f) return;
            var level = YardLayout.QuayLevel;
            var mid = ShipCoordinates.YardToUnity((a.x + b.x) / 2f, (a.y + b.y) / 2f, level);
            var rotation = Quaternion.LookRotation(ShipCoordinates.YardToUnity(b.x - a.x, b.y - a.y, 0f), Vector3.up);
            var road = MetricBox.Create("Road", parent, new Vector3(width, 0.2f, length + width), _palette.Get("road"));
            road.transform.SetPositionAndRotation(mid, rotation);
            for (var d = 3f; d + 3f < length; d += 9f)
            {
                var at = Vector2.Lerp(a, b, (d + 1.5f) / length);
                var mark = MetricBox.Create("CentreLine", parent, new Vector3(0.18f, 0.02f, 3f), _palette.Get("road_marking"));
                mark.transform.SetPositionAndRotation(ShipCoordinates.YardToUnity(at.x, at.y, level + 0.11f), rotation);
            }
        }

        /// <summary>A bus shelter beside the road at the stop: roof, back glass, bench and a sign with the route colours.</summary>
        private void Shelter(Transform parent, ShuttleStopRow stop, List<ShuttleRouteRow> serving, SpatialLink[] links)
        {
            var at = new Vector2(stop.x, stop.y);
            var (along, width) = RoadAt(at, links);
            var side = new Vector2(-along.y, along.x);
            var place = at + side * (width / 2f + 2.6f);
            var root = new GameObject("Stop " + stop.id);
            root.transform.SetParent(parent, false);
            root.transform.SetPositionAndRotation(ShipCoordinates.YardToUnity(place.x, place.y, YardLayout.QuayLevel),
                Quaternion.LookRotation(ShipCoordinates.YardToUnity(-side.x, -side.y, 0f), Vector3.up));
            void Part(string paint, Vector3 size, Vector3 local, Material material = null)
            {
                var go = MetricBox.Create(paint, root.transform, size, material ? material : _palette.Get(paint));
                go.transform.localPosition = local;
            }

            Part("crane_dark", new Vector3(0.12f, 2.6f, 0.12f), new Vector3(-2.1f, 1.3f, 0.7f));
            Part("crane_dark", new Vector3(0.12f, 2.6f, 0.12f), new Vector3(2.1f, 1.3f, 0.7f));
            Part("shop_roof", new Vector3(4.8f, 0.14f, 2.0f), new Vector3(0f, 2.66f, 0.1f));
            Part("glass", new Vector3(4.3f, 1.9f, 0.06f), new Vector3(0f, 1.25f, 0.95f));
            Part("fitting", new Vector3(2.6f, 0.08f, 0.45f), new Vector3(0f, 0.48f, 0.65f));
            Part("crane_dark", new Vector3(0.08f, 3.4f, 0.08f), new Vector3(2.9f, 1.7f, -0.2f));
            for (var i = 0; i < Mathf.Max(1, serving.Count); i++)
            {
                var colour = serving.Count > 0 ? Colour(serving[i].color) : _palette.Get("fitting");
                Part("sign", new Vector3(0.9f, 0.5f, 0.05f), new Vector3(2.9f, 3.1f - i * 0.56f, -0.24f), colour);
            }

            var collider = root.AddComponent<BoxCollider>();
            collider.center = new Vector3(0.4f, 1.6f, 0.4f);
            collider.size = new Vector3(6f, 3.4f, 2.4f);
            var names = string.Join("·", serving.Select(r => r.id));
            HoverTarget.Attach(root, "셔틀 정류장", stop.name, serving.Count > 0 ? names + " 노선 · 길찾기에서 출발·도착으로 지정" : "운행 노선 없음")
                .Identify(TargetCategory.Prop, StopPrefix + stop.id);
        }

        /// <summary>Direction and width of the road nearest a yard point (for placing a shelter beside it).</summary>
        public static (Vector2 Along, float Width) RoadAt(Vector2 point, IEnumerable<SpatialLink> links)
        {
            var best = float.MaxValue;
            var result = (Vector2.right, 8f);
            foreach (var link in links)
            {
                var points = link.Points();
                for (var i = 0; i + 1 < points.Length; i++)
                {
                    var ab = points[i + 1] - points[i];
                    if (ab.sqrMagnitude < 0.01f) continue;
                    var t = Mathf.Clamp01(Vector2.Dot(point - points[i], ab) / ab.sqrMagnitude);
                    var d = Vector2.Distance(point, points[i] + ab * t);
                    if (d < best)
                    {
                        best = d;
                        result = (ab.normalized, link.width_m > 0f ? link.width_m : 8f);
                    }
                }
            }

            return result;
        }

        public Material ColourMaterial(string hex) => Colour(hex);

        private Material Colour(string hex)
        {
            hex ??= "#1568a5";
            if (_colours.TryGetValue(hex, out var material)) return material;
            var colour = YardSpatial.ParseColor(hex, new Color(0.08f, 0.41f, 0.65f));
            material = _palette.Create("route " + hex);
            material.color = colour;
            if (material.HasProperty("_EmissionColor"))
            {
                material.EnableKeyword("_EMISSION");
                material.SetColor("_EmissionColor", colour * 0.35f);
            }

            _colours[hex] = material;
            return material;
        }

        // ------------------------------------------------------------------ route

        // A route is drawn as ribbons on the quay: a dark casing under every leg so it stands out from roads and paving,
        // ride legs in the route colour, drives orange, walks blue with white dashes. It grows from the origin to the
        // destination over RevealSeconds; the meshes are reused frame to frame while it grows.
        public const float RevealSeconds = 1.1f;
        private sealed class Piece
        {
            public Vector2[] Path;
            public float Start, Length, Width, Dash, Gap, Lift;
            public Mesh Mesh;
        }

        private readonly List<Piece> _pieces = new List<Piece>();
        private float _revealStart = -1f, _planLength;

        /// <summary>
        /// Ribbon widths grow with the camera height (×1 close up to ×6 over the whole yard) so the route stays readable
        /// in the map view; meshes are rebuilt only when this changes by more than 15 %.
        /// </summary>
        public float WidthScale { get; private set; } = 1f;

        public RouteResult PlanResult { get; private set; }
        public RouteOptionRow PlanOption { get; private set; }

        /// <summary>Draws one route option (ERP /api/route) and frames it with the camera; null clears route and pieces.</summary>
        public void ShowPlan(RouteResult result, RouteOptionRow option, bool focus = true)
        {
            Group(ref _plan, "RoutePlan");
            _pieces.Clear();
            PlanResult = option != null ? result : null;
            PlanOption = option;
            _planBounds = null;
            if (option == null) return;
            var all = new List<Vector2>();
            var start = 0f;
            foreach (var leg in option.legs)
            {
                var points = leg.Points();
                if (points.Length < 2) continue;
                all.AddRange(points);
                var length = 0f;
                for (var i = 1; i < points.Length; i++) length += Vector2.Distance(points[i - 1], points[i]);
                void Add(float width, Material material, float dash, float gap, float lift) =>
                    _pieces.Add(Make(points, start, length, width, material, dash, gap, lift));
                switch (leg.kind)
                {
                    case "ride":
                        Add(9f, Colour("#0e2233"), 0f, 0f, RibbonLift - .03f);
                        Add(6.4f, Colour(leg.color), 0f, 0f, RibbonLift);
                        break;
                    case "drive":
                        Add(8.4f, Colour("#0e2233"), 0f, 0f, RibbonLift - .03f);
                        Add(5.6f, Colour("#e9822e"), 0f, 0f, RibbonLift);
                        break;
                    default:
                        Add(8.6f, Colour("#0e2233"), 0f, 0f, RibbonLift - .03f);
                        Add(6.2f, Colour("#1f6fe0"), 0f, 0f, RibbonLift);
                        Add(2.4f, Colour("#ffffff"), 6f, 5f, RibbonLift + .03f);
                        break;
                }

                start += length;
            }

            _planLength = start;
            _revealStart = Time.unscaledTime;
            UpdateReveal();
            if (result?.@from != null) all.Add(new Vector2(result.@from.x, result.@from.y));
            if (result?.to != null) all.Add(new Vector2(result.to.x, result.to.y));
            if (all.Count == 0) return;
            var bounds = new Bounds(ShipCoordinates.YardToUnity(all[0].x, all[0].y, YardLayout.QuayLevel), Vector3.zero);
            foreach (var p in all) bounds.Encapsulate(ShipCoordinates.YardToUnity(p.x, p.y, YardLayout.QuayLevel));
            bounds.Expand(new Vector3(40f, 20f, 40f));
            _planBounds = bounds;
            if (focus) FocusPlan();
        }

        private Piece Make(Vector2[] path, float start, float length, float width, Material material, float dash, float gap, float lift)
        {
            var go = new GameObject("Ribbon");
            go.transform.SetParent(_plan, false);
            var mesh = new Mesh { name = "Route ribbon" };
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            var renderer = go.AddComponent<MeshRenderer>();
            renderer.sharedMaterial = material;
            renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            return new Piece { Path = path, Start = start, Length = length, Width = width, Dash = dash, Gap = gap, Lift = lift, Mesh = mesh };
        }

        /// <summary>Grows the ribbons with the reveal; afterwards nothing is rebuilt.</summary>
        private void UpdateReveal()
        {
            if (_revealStart < 0f) return;
            var t = Mathf.Clamp01((Time.unscaledTime - _revealStart) / RevealSeconds);
            var shown = _planLength * (1f - Mathf.Pow(1f - t, 3f));
            foreach (var piece in _pieces)
            {
                var visible = Mathf.Clamp(shown - piece.Start, 0f, piece.Length);
                var points = visible >= piece.Length ? (IReadOnlyList<Vector2>)piece.Path : Cut(piece.Path, visible);
                var k = WidthScale;
                RibbonInto(piece.Mesh, points, piece.Width * k, piece.Dash * k, piece.Gap * k, YardLayout.QuayLevel + piece.Lift);
            }

            if (t >= 1f) _revealStart = -1f;
        }

        private void Update()
        {
            var camera = Camera.main;
            if (camera != null)
            {
                var scale = Mathf.Clamp((camera.transform.position.y - YardLayout.QuayLevel) / 260f, 1f, 6f);
                if (Mathf.Abs(scale / WidthScale - 1f) > .15f)
                {
                    WidthScale = scale;
                    if (_revealStart < 0f && _pieces.Count > 0)
                        foreach (var piece in _pieces)
                            RibbonInto(piece.Mesh, piece.Path, piece.Width * scale, piece.Dash * scale, piece.Gap * scale, YardLayout.QuayLevel + piece.Lift);
                }
            }

            UpdateReveal();
        }

        /// <summary>The route is still growing (no flow arrows over it yet).</summary>
        public bool Revealing => _revealStart >= 0f;

        /// <summary>The first `length` metres of a polyline.</summary>
        public static List<Vector2> Cut(IReadOnlyList<Vector2> path, float length)
        {
            var points = new List<Vector2> { path[0] };
            for (var i = 1; i < path.Count && length > 0f; i++)
            {
                var piece = Vector2.Distance(path[i - 1], path[i]);
                points.Add(length >= piece ? path[i] : Vector2.Lerp(path[i - 1], path[i], length / piece));
                length -= piece;
            }

            return points;
        }

        private Bounds? _planBounds;

        /// <summary>Frames the route on show (camera mode 전체 경로).</summary>
        public void FocusPlan()
        {
            if (_planBounds is Bounds bounds) FindFirstObjectByType<OrbitCameraRig>()?.Focus(bounds);
        }

        /// <summary>World bounds of the yard's roads, stops and facilities (the route finder's map view).</summary>
        public Bounds? YardBounds()
        {
            var points = Source.Spatial.links.SelectMany(l => l.Points()).Concat(Source.Shuttle.stops.Select(s => new Vector2(s.x, s.y))).ToList();
            if (points.Count == 0) return null;
            var bounds = new Bounds(ShipCoordinates.YardToUnity(points[0].x, points[0].y, YardLayout.QuayLevel), Vector3.zero);
            foreach (var p in points) bounds.Encapsulate(ShipCoordinates.YardToUnity(p.x, p.y, YardLayout.QuayLevel));
            return bounds;
        }

        public void SetStopsVisible(bool visible)
        {
            if (_stops != null) _stops.gameObject.SetActive(visible);
        }

        /// <summary>
        /// The nearest point a pedestrian can reach on the ERP road network (links not closed to walking) and how far it
        /// is: a map click off the roads is moved there before routing.
        /// </summary>
        public bool NearestWalkable(Vector2 point, out Vector2 onRoad, out float distance)
        {
            onRoad = point;
            distance = float.MaxValue;
            foreach (var link in Source.Spatial.links)
            {
                if (link.access == "통행 금지" || link.access == "차량 전용") continue;
                var points = link.Points();
                for (var i = 1; i < points.Length; i++)
                {
                    var ab = points[i] - points[i - 1];
                    if (ab.sqrMagnitude < 1e-4f) continue;
                    var q = points[i - 1] + ab * Mathf.Clamp01(Vector2.Dot(point - points[i - 1], ab) / ab.sqrMagnitude);
                    var d = Vector2.Distance(point, q);
                    if (d < distance) { distance = d; onRoad = q; }
                }
            }

            return distance < float.MaxValue;
        }

        public static Mesh RibbonMesh(IReadOnlyList<Vector2> points, float width, float dash, float gap, float height)
        {
            var mesh = new Mesh { name = "Route ribbon" };
            RibbonInto(mesh, points, width, dash, gap, height);
            return mesh;
        }

        /// <summary>Quads along the polyline (Unity space, upward normals) written into an existing mesh (reused while revealing).</summary>
        public static void RibbonInto(Mesh mesh, IReadOnlyList<Vector2> points, float width, float dash, float gap, float height)
        {
            var vertices = new List<Vector3>();
            var triangles = new List<int>();
            var half = width / 2f;
            var carried = 0f;   // distance into the current dash pattern
            for (var i = 0; i + 1 < points.Count; i++)
            {
                var a = points[i];
                var b = points[i + 1];
                var length = Vector2.Distance(a, b);
                if (length < 0.01f) continue;
                var along = (b - a) / length;
                var across = new Vector2(-along.y, along.x) * half;
                var pieces = new List<(float From, float To)>();
                if (dash <= 0f)
                {
                    pieces.Add((0f, length));
                }
                else
                {
                    var period = dash + gap;
                    for (var s = -carried; s < length; s += period)
                    {
                        var from = Mathf.Max(0f, s);
                        var to = Mathf.Min(length, s + dash);
                        if (to > from + 0.05f) pieces.Add((from, to));
                    }

                    carried = (carried + length) % period;
                }

                foreach (var (from, to) in pieces)
                {
                    // Solid pieces overlap their neighbours by half a width so corners stay closed.
                    var p0 = a + along * (from - (dash <= 0f && i > 0 ? half : 0f));
                    var p1 = a + along * to;
                    var start = vertices.Count;
                    foreach (var p in new[] { p0 - across, p0 + across, p1 + across, p1 - across })
                        vertices.Add(ShipCoordinates.YardToUnity(p.x, p.y, height));
                    // Seen from above (Unity x right, z up) right side → left side → ahead is clockwise: faces up.
                    triangles.AddRange(new[] { start, start + 1, start + 2, start, start + 2, start + 3 });
                }
            }

            mesh.Clear();
            mesh.SetVertices(vertices);
            mesh.SetTriangles(triangles, 0);
            mesh.RecalculateNormals();
            mesh.RecalculateBounds();
        }

        // ------------------------------------------------------------------ picking

        /// <summary>
        /// What a screen point shows for the route finder: a shuttle stop shelter (its stop ID) or the quay-level
        /// ground (yard metres). False above the horizon.
        /// </summary>
        public static bool TryPick(Camera camera, Vector2 screen, out Vector2 yard, out string stopId)
        {
            yard = Vector2.zero;
            stopId = null;
            if (camera == null) return false;
            var ray = camera.ScreenPointToRay(screen);
            if (Physics.Raycast(ray, out var hit, 6000f))
            {
                var target = hit.collider.GetComponentInParent<HoverTarget>();
                if (target != null && target.Id != null && target.Id.StartsWith(StopPrefix, System.StringComparison.Ordinal))
                {
                    stopId = target.Id.Substring(StopPrefix.Length);
                    return true;
                }
            }

            var plane = new Plane(Vector3.up, new Vector3(0f, YardLayout.QuayLevel, 0f));
            if (!plane.Raycast(ray, out var distance)) return false;
            var p = ray.GetPoint(distance);
            yard = new Vector2(p.x, p.z);
            return true;
        }
    }
}
