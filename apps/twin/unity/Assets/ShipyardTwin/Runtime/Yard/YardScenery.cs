using System;
using System.Collections.Generic;
using System.Linq;
using GrowthLab.Core;
using UnityEngine;

namespace ShipyardTwin
{
    /// <summary>Scenery plan written by pipeline/generate_scenery.py (yard metres, x seaward, y along shore).</summary>
    [Serializable]
    public sealed class SceneryFile
    {
        public string format;
        public Road[] roads = new Road[0];
        public PropPlacement[] props = new PropPlacement[0];
        public Route[] routes = new Route[0];
        public RoadLink[] links = new RoadLink[0];

        public static SceneryFile Parse(string json)
        {
            var file = JsonUtility.FromJson<SceneryFile>(json);
            if (file == null || file.format != "shipyard-scenery/1")
            {
                throw new FormatException("Not a shipyard-scenery/1 file (run pipeline/generate_scenery.py).");
            }

            file.roads ??= new Road[0];
            file.props ??= new PropPlacement[0];
            file.routes ??= new Route[0];
            file.links ??= new RoadLink[0];
            foreach (var link in file.links)
            {
                link.points ??= new LinkPoint[0];
            }

            return file;
        }
    }

    /// <summary>Road centre line (yard metres, any heading); a bridge is drawn on a deck where it leaves the paving.</summary>
    [Serializable]
    public sealed class Road
    {
        public float x0, y0, x1, y1, width;
        public bool bridge;
    }

    /// <summary>
    /// Where the road network joins two coastal zones (main yard → south lines): named yard points in driving order,
    /// each on a road centre line (junction, bridge ends, end of the access road), for route finding across zones.
    /// </summary>
    [Serializable]
    public sealed class RoadLink
    {
        public string id;
        public string from;
        public string to;
        public float bridge_m;
        public LinkPoint[] points = new LinkPoint[0];

        public Vector2[] Path() => points.Select(p => new Vector2(p.x, p.y)).ToArray();
    }

    [Serializable]
    public sealed class LinkPoint
    {
        public string id;
        public float x, y;
    }

    [Serializable]
    public sealed class PropPlacement
    {
        public string model;
        public float x, y, heading;
    }

    /// <summary>A vehicle driving along yard points; JsonUtility cannot read nested arrays, so points come flattened.</summary>
    [Serializable]
    public sealed class Route
    {
        public string model;
        public float speed;
        public bool loop;
        public float[] path = new float[0];

        public Vector2[] Points()
        {
            var points = new Vector2[path.Length / 2];
            for (var i = 0; i < points.Length; i++)
            {
                points[i] = new Vector2(path[2 * i], path[2 * i + 1]);
            }

            return points;
        }
    }

    /// <summary>Position and heading along a polyline; closed loops wrap, open paths drive back and forth.</summary>
    public static class RouteMath
    {
        public static float Length(IReadOnlyList<Vector2> points, bool loop)
        {
            var length = 0f;
            var count = loop ? points.Count : points.Count - 1;
            for (var i = 0; i < count; i++)
            {
                length += Vector2.Distance(points[i], points[(i + 1) % points.Count]);
            }

            return length;
        }

        /// <summary>Yard position and heading (degrees from +x toward +y) at a travelled distance.</summary>
        public static (Vector2 Position, float Heading) At(IReadOnlyList<Vector2> points, bool loop, float distance)
        {
            if (points.Count < 2)
            {
                return (points.Count == 1 ? points[0] : Vector2.zero, 0f);
            }

            var total = Length(points, loop);
            var reverse = false;
            if (loop)
            {
                distance = Mathf.Repeat(distance, total);
            }
            else
            {
                distance = Mathf.Repeat(distance, 2f * total);
                if (distance > total)
                {
                    distance = 2f * total - distance;
                    reverse = true;
                }
            }

            var count = loop ? points.Count : points.Count - 1;
            for (var i = 0; i < count; i++)
            {
                var a = points[i];
                var b = points[(i + 1) % points.Count];
                var segment = Vector2.Distance(a, b);
                if (distance <= segment || i == count - 1)
                {
                    var direction = segment > 1e-4f ? (b - a) / segment : Vector2.right;
                    if (reverse)
                    {
                        direction = -direction;
                    }

                    var heading = Mathf.Atan2(direction.y, direction.x) * Mathf.Rad2Deg;
                    return (a + (b - a) * Mathf.Clamp01(segment > 1e-4f ? distance / segment : 0f), Mathf.Repeat(heading, 360f));
                }

                distance -= segment;
            }

            return (points[points.Count - 1], 0f);
        }
    }

    /// <summary>Shared meshes for generated props (Resources/ShipyardTwin/Props/&lt;model&gt;.obj.bytes), parsed once.</summary>
    public static class PropLibrary
    {
        private static readonly Dictionary<string, (Mesh Mesh, string[] Paints)> Cache = new Dictionary<string, (Mesh, string[])>();

        public const string Folder = "ShipyardTwin/Props/";

        /// <summary>Shared mesh and paint names of a model, for instancing or mesh combining.</summary>
        public static bool TryGet(string model, out Mesh mesh, out string[] paints)
        {
            mesh = null;
            paints = null;
            if (!Load(model, out var entry))
            {
                return false;
            }

            (mesh, paints) = entry;
            return true;
        }

        private static bool Load(string model, out (Mesh Mesh, string[] Paints) entry)
        {
            if (!Cache.TryGetValue(model, out entry))
            {
                var text = Resources.Load<TextAsset>(Folder + model + ".obj");
                if (text == null)
                {
                    return false;
                }

                var parsed = ObjMeshParser.Parse(text.text);
                Resources.UnloadAsset(text);
                entry = (ObjMeshParser.ToMesh(parsed, model), parsed.Materials.ToArray());
                Cache[model] = entry;
            }

            return true;
        }

        /// <summary>Many copies of a model merged into one renderer (one submesh per paint); false when missing.</summary>
        public static bool Combine(string model, IReadOnlyList<Matrix4x4> placements, ShipPalette palette, Transform parent, string name)
        {
            if (placements.Count == 0 || !Load(model, out var entry))
            {
                return false;
            }

            var parts = new CombineInstance[entry.Mesh.subMeshCount];
            for (var k = 0; k < parts.Length; k++)
            {
                var part = new Mesh { indexFormat = UnityEngine.Rendering.IndexFormat.UInt32 };
                part.CombineMeshes(placements.Select(m => new CombineInstance { mesh = entry.Mesh, subMeshIndex = k, transform = m }).ToArray(), true, true);
                parts[k] = new CombineInstance { mesh = part, transform = Matrix4x4.identity };
            }

            var mesh = new Mesh { name = name, indexFormat = UnityEngine.Rendering.IndexFormat.UInt32 };
            mesh.CombineMeshes(parts, false, false);
            var go = new GameObject(name + " " + model);
            go.transform.SetParent(parent, false);
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            go.AddComponent<MeshRenderer>().sharedMaterials = entry.Paints.Select(palette.Get).ToArray();
            return true;
        }

        public static bool TryCreate(string model, ShipPalette palette, Transform parent, out GameObject instance)
        {
            instance = null;
            if (!Load(model, out var entry))
            {
                return false;
            }

            instance = new GameObject(model);
            instance.transform.SetParent(parent, false);
            instance.AddComponent<MeshFilter>().sharedMesh = entry.Mesh;
            instance.AddComponent<MeshRenderer>().sharedMaterials = entry.Paints.Select(palette.Get).ToArray();
            return true;
        }
    }

    /// <summary>
    /// Roads with lane markings, parked props (office, gatehouse, cars, light towers, quay cranes, stock) and
    /// vehicles driving their routes, from Resources/ShipyardTwin/scenery.json. Purely visual: nothing here comes
    /// from the ERP; regenerate with pipeline/generate_scenery.py when the yard layout changes.
    /// </summary>
    public sealed class YardScenery : MonoBehaviour, ICoreConsumer
    {
        public const string Resource = "ShipyardTwin/scenery";

        /// <summary>Scenery buildings that are not ERP facilities, named for the hover tooltip.</summary>
        private static readonly Dictionary<string, string> Buildings = new Dictionary<string, string>
        {
            { "office", "사무동" }, { "gatehouse", "정문 경비실" },
        };

        /// <summary>Scenery vehicles and machines: named and clickable, shown as background equipment (not in the ERP).</summary>
        public static readonly Dictionary<string, (string Kind, string Name)> Machines = new Dictionary<string, (string, string)>
        {
            { "car_white", ("차량", "업무용 승용차") }, { "car_silver", ("차량", "업무용 승용차") }, { "car_black", ("차량", "업무용 승용차") },
            { "car_red", ("차량", "업무용 승용차") }, { "truck", ("차량", "자재 운반 트럭") }, { "forklift", ("중장비", "지게차") },
            { "transporter", ("중장비", "블록 트랜스포터") }, { "luffing_crane", ("중장비", "러핑 크레인") },
        };

        private readonly List<(Transform Vehicle, Vector2[] Points, bool Loop, float Speed, float Offset,
            MeshRenderer Loaded, GameObject Empty)> _vehicles =
            new List<(Transform, Vector2[], bool, float, float, MeshRenderer, GameObject)>();

        private ShipPalette _palette;
        private YardDisplayLayers _displayLayers;
        private float _time;

        public void Construct(CoreContext context)
        {
            if (_palette != null || !context.Services.TryGet(out _palette))
            {
                return;
            }

            var asset = Resources.Load<TextAsset>(Resource);
            if (asset == null)
            {
                context.Log.Warning("ShipyardTwin", "No scenery (Resources/" + Resource + "); run pipeline/generate_scenery.py.");
                return;
            }

            var scenery = SceneryFile.Parse(asset.text);
            var roads = scenery.roads.Where(r => r.width > 0f &&
                new Vector2(r.x1 - r.x0, r.y1 - r.y0).sqrMagnitude >= 0.25f).OrderByDescending(r => r.width).ToList();
            var laid = new List<List<Vector2>>();
            foreach (var road in roads)
            {
                BuildRoad(road, roads, laid);
            }

            if (roads.Any(r => r.bridge))
            {
                context.Services.TryGet<TwinFile>(out var twin);
                var paved = PavedTest(twin);
                foreach (var road in roads.Where(r => r.bridge))
                {
                    BuildBridge(road, paved);
                }
            }

            var missing = 0;
            context.Services.TryGet(out _displayLayers);
            var buildings = _displayLayers?.ParentFor(transform, YardDisplayLayer.Buildings) ?? transform;
            var vehicles = _displayLayers?.ParentFor(transform, YardDisplayLayer.Vehicles) ?? transform;
            var cranes = _displayLayers?.ParentFor(transform, YardDisplayLayer.Cranes) ?? transform;
            // With ERP rail cranes the RailCraneView draws (and moves) the quay and dock jib cranes instead.
            var railCranes = context.Services.TryGet<YardDataSource>(out var source) && RailCraneView.HasRails(source);
            _equipmentSource = source;
            _equipmentParent = vehicles;
            if (_equipmentSource != null)
            {
                _equipmentSource.Changed += RefreshYardEquipment;
                RefreshYardEquipment();
            }

            foreach (var prop in scenery.props.Where(p => !p.model.StartsWith("GY-", StringComparison.Ordinal) &&
                                                          !(railCranes && p.model == RailCraneView.Model)))
            {
                var isBuilding = Buildings.TryGetValue(prop.model, out var label);
                var isMachine = Machines.TryGetValue(prop.model, out var machine);
                var parent = prop.model == RailCraneView.Model ? cranes : isBuilding ? buildings : isMachine ? vehicles : transform;
                if (PropLibrary.TryCreate(prop.model, _palette, parent, out var go))
                {
                    Place(go.transform, new Vector2(prop.x, prop.y), prop.heading);
                    if (isBuilding)
                    {
                        HoverTarget.Attach(go, "시설", label, "부대 건물 (ERP 시설 아님)").Identify(TargetCategory.Prop, prop.model);
                    }
                    else if (isMachine)
                    {
                        var target = AttachSceneryMachine(go, prop.model, machine);
                        target.IsHeavyEquipment = machine.Kind == "중장비" && prop.model != RailCraneView.Model;
                        if (prop.model == RailCraneView.Model)
                            target.CraneHazard = WalkHazardShape.Circle(
                                RailCraneMotion.DangerRadius(CraneKinematicsRow.Default), estimated: true);
                    }
                }
                else
                {
                    missing++;
                }
            }

            for (var i = 0; i < scenery.routes.Length; i++)
            {
                var route = scenery.routes[i];
                var points = route.Points();
                if (points.Length >= 2 && PropLibrary.TryCreate(route.model, _palette, vehicles, out var go))
                {
                    var model = route.model == "transporter_loaded" ? "transporter" : route.model;
                    if (Machines.TryGetValue(model, out var machine) && machine.Kind == "중장비" && model != RailCraneView.Model)
                    {
                        // Pick the vehicle body rather than the removable cargo above it.
                        var mesh = PropLibrary.TryGet(model, out var body, out _) ? body : go.GetComponent<MeshFilter>().sharedMesh;
                        var collider = go.AddComponent<BoxCollider>();
                        collider.center = mesh.bounds.center;
                        collider.size = mesh.bounds.size;
                        AttachSceneryMachine(go, model, machine).IsHeavyEquipment = true;
                    }
                    GameObject empty = null;
                    if (route.model == "transporter_loaded") PropLibrary.TryCreate("transporter", _palette, go.transform, out empty);
                    if (empty != null) empty.SetActive(false);
                    var loaded = empty != null ? go.GetComponent<MeshRenderer>() : null;
                    _vehicles.Add((go.transform, points, route.loop, Mathf.Max(0.1f, route.speed), i * 37f, loaded, empty));
                }
            }

            if (missing > 0)
            {
                context.Log.Warning("ShipyardTwin", missing + " scenery models missing.");
            }

            Update();
        }

        private static HoverTarget AttachSceneryMachine(GameObject go, string model, (string Kind, string Name) machine) =>
            HoverTarget.Attach(go, machine.Kind, machine.Name, "야드 배경 " + machine.Kind + " (ERP 장비 아님)")
                .Identify(TargetCategory.Prop, model);

        /// <summary>
        /// Shows or hides the decorative vehicles on their scripted routes. They are hidden while the shared ERP replay
        /// runs, so the only vehicles moving are the ERP equipment it reports.
        /// </summary>
        public void ShowTraffic(bool visible)
        {
            foreach (var entry in _vehicles)
            {
                if (entry.Vehicle != null) entry.Vehicle.gameObject.SetActive(visible);
            }
        }

        private void Update()
        {
            _time += Time.deltaTime;
            var showCargo = _displayLayers?.IsVisible(YardDisplayLayer.Blocks) ?? true;
            foreach (var (vehicle, points, loop, speed, offset, loaded, empty) in _vehicles)
            {
                var (position, heading) = RouteMath.At(points, loop, offset + _time * speed);
                Place(vehicle, position, heading);
                if (loaded != null && loaded.enabled != showCargo)
                {
                    loaded.enabled = showCargo;
                    empty.SetActive(!showCargo);
                }
            }
        }

        private YardDataSource _equipmentSource;
        private Transform _equipmentParent;
        private readonly List<GameObject> _yardEquipment = new List<GameObject>();

        private void OnDestroy()
        {
            if (_equipmentSource != null) _equipmentSource.Changed -= RefreshYardEquipment;
        }

        private void RefreshYardEquipment()
        {
            foreach (var item in _yardEquipment) Destroy(item);
            _yardEquipment.Clear();
            var model = _equipmentSource.Model;
            foreach (var spec in model?.Source?.equipment_specs ?? Array.Empty<YardEquipmentSpec>())
            {
                if (spec.equipment_type != "지게차") continue;
                var station = model.Facilities.FirstOrDefault(f => f.location == spec.station && f.HasFootprint);
                if (station == null || !PropLibrary.TryCreate("forklift", _palette, _equipmentParent, out var item)) continue;

                var angle = station.heading_deg * Mathf.Deg2Rad;
                var side = new Vector2(-Mathf.Sin(angle), Mathf.Cos(angle));
                var position = new Vector2(station.x, station.y) + side * (station.size_y_m / 2f + 4f);
                Place(item.transform, position, station.heading_deg);
                var detail = $"{spec.equipment_type} · {spec.capacity_t:0.#} t · {HoverTarget.FacilityTitle(station)}";
                HoverTarget.Attach(item, "중장비", spec.equipment, detail)
                    .Identify(TargetCategory.Vehicle, spec.equipment, place: spec.station).IsHeavyEquipment = true;
                _yardEquipment.Add(item);
            }
        }

        private static void Place(Transform t, Vector2 yard, float heading)
        {
            t.SetPositionAndRotation(ShipCoordinates.YardToUnity(yard.x, yard.y, YardLayout.QuayLevel), ShipCoordinates.HeadingToUnity(heading));
        }

        /// <summary>Rendered road surface in yard metres: the centre line plus half a width past each end (fills corners).</summary>
        public static (Vector2 A, Vector2 B, Vector2 Along, Vector2 Across, float HalfLength, float HalfWidth) Surface(Road road)
        {
            var a = new Vector2(road.x0, road.y0);
            var b = new Vector2(road.x1, road.y1);
            var along = (b - a).sqrMagnitude > 1e-6f ? (b - a).normalized : Vector2.right;
            return (a, b, along, new Vector2(-along.y, along.x), Vector2.Distance(a, b) / 2f + road.width / 2f, road.width / 2f);
        }

        /// <summary>True when a yard point lies on another road's surface (a junction), with a small margin.</summary>
        public static bool OnOtherRoad(Vector2 p, Road self, IEnumerable<Road> roads, float margin = 0.3f)
        {
            foreach (var other in roads)
            {
                if (ReferenceEquals(other, self))
                {
                    continue;
                }

                var s = Surface(other);
                var d = p - (s.A + s.B) / 2f;
                if (Mathf.Abs(Vector2.Dot(d, s.Along)) <= s.HalfLength + margin && Mathf.Abs(Vector2.Dot(d, s.Across)) <= s.HalfWidth + margin)
                {
                    return true;
                }
            }

            return false;
        }

        private void BuildRoad(Road road, IReadOnlyList<Road> roads, List<List<Vector2>> laid)
        {
            var level = YardLayout.QuayLevel + 0.10f;
            var a = ShipCoordinates.YardToUnity(road.x0, road.y0, level);
            var b = ShipCoordinates.YardToUnity(road.x1, road.y1, level);
            var length = Vector3.Distance(a, b);
            if (length < 0.5f)
            {
                return;
            }

            var rotation = Quaternion.LookRotation(b - a, Vector3.up);
            var surface = Surface(road);
            var heading = Mathf.Atan2(surface.Along.y, surface.Along.x) * Mathf.Rad2Deg;
            var footprint = Polygon2D.Oriented((surface.A + surface.B) / 2f, heading,
                -surface.HalfLength, surface.HalfLength, -surface.HalfWidth, surface.HalfWidth);
            var pieces = new List<List<Vector2>> { footprint };
            foreach (var junction in laid)
            {
                pieces = pieces.SelectMany(piece => Polygon2D.ClipConvex(piece, junction).Count >= 3
                    ? Polygon2D.Subtract(piece, junction)
                    : new List<List<Vector2>> { piece }).ToList();
            }

            laid.Add(footprint);
            foreach (var piece in pieces)
            {
                var surfaceObject = new GameObject("Road");
                surfaceObject.transform.SetParent(transform, false);
                surfaceObject.AddComponent<MeshFilter>().sharedMesh = Polygon2D.Flat(piece, level);
                var renderer = surfaceObject.AddComponent<MeshRenderer>();
                renderer.sharedMaterial = _palette.Get("road");
                renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            }
            var start = new Vector2(road.x0, road.y0);
            var dir = (new Vector2(road.x1, road.y1) - start) / length;
            var across = new Vector2(-dir.y, dir.x);
            // Dashed centre line, left out inside junctions.
            for (var d = 3f; d < length - 3f; d += 9f)
            {
                if (OnOtherRoad(start + dir * (d + 2f), road, roads) || OnOtherRoad(start + dir * (d - 2f), road, roads))
                {
                    continue;
                }

                Strip("CentreLine", a + (b - a) * (d / length) + Vector3.up * 0.02f, rotation, new Vector3(0.18f, 0.02f, 4f), "road_marking");
            }

            // Solid edge lines, broken where another road joins or crosses (sampled every 0.5 m).
            foreach (var side in new[] { -1f, 1f })
            {
                var offset = across * side * (road.width / 2f - 0.4f);
                float? runStart = null;
                for (var d = 0f; d <= length + 0.01f; d += 0.5f)
                {
                    var free = !OnOtherRoad(start + dir * d + offset, road, roads);
                    if (free && runStart == null)
                    {
                        runStart = d;
                    }

                    if ((!free || d + 0.5f > length + 0.01f) && runStart != null)
                    {
                        var end = free ? length : d - 0.5f;
                        if (end - runStart.Value > 1f)
                        {
                            var mid = start + dir * ((runStart.Value + end) / 2f) + offset;
                            Strip("EdgeLine", ShipCoordinates.YardToUnity(mid.x, mid.y, level + 0.02f), rotation,
                                new Vector3(0.14f, 0.02f, end - runStart.Value), "road_marking");
                        }

                        runStart = null;
                    }
                }
            }
        }

        /// <summary>Metres a bridge deck runs onto the paving past its last open-water sample (covers oblique edges).</summary>
        public const float BridgeBearing = 6f;

        /// <summary>Distance between bridge piers (m).</summary>
        public const float PierPitch = 30f;

        /// <summary>Depth of the bridge girder below its top (m).</summary>
        public const float GirderDepth = 1.8f;

        /// <summary>True for yard points on a paved site (any coastal zone of the yard plan); never without a plan.</summary>
        public static Func<Vector2, bool> PavedTest(TwinFile twin)
        {
            if (twin?.yard?.facilities == null || !twin.yard.facilities.Any(f => f.kind == "도크" && f.HasFootprint))
            {
                return _ => false;
            }

            var sites = YardLayout.Zones(twin).Select(z => (Zone: z, Site: YardEnvironment.SiteOutline(z))).Where(s => s.Site.Count >= 3).ToList();
            return p => sites.Any(s => Polygon2D.Contains(s.Site, s.Zone.ToLocal(p)));
        }

        /// <summary>
        /// Stretch of a bridge road off the paving: distances along its centre line from the start (surface ends
        /// included, sampled every metre) of the first and last point off the paving. Null when it stays on the paving.
        /// </summary>
        public static (float From, float To)? BridgeSpan(Road road, Func<Vector2, bool> paved)
        {
            var s = Surface(road);
            var length = Vector2.Distance(s.A, s.B);
            float? first = null, last = null;
            for (var d = -road.width / 2f; d <= length + road.width / 2f; d += 1f)
            {
                if (paved(s.A + s.Along * d)) continue;
                first ??= d;
                last = d;
            }

            return first == null ? ((float, float)?)null : (first.Value, last.Value);
        }

        /// <summary>The girder's stretch: the open span run <see cref="BridgeBearing"/> onto the paving, within the road surface.</summary>
        public static (float From, float To) DeckSpan(Road road, (float From, float To) open)
        {
            var length = Vector2.Distance(new Vector2(road.x0, road.y0), new Vector2(road.x1, road.y1));
            return (Mathf.Max(open.From - BridgeBearing, -road.width / 2f), Mathf.Min(open.To + BridgeBearing, length + road.width / 2f));
        }

        /// <summary>
        /// Deck under a bridge road where it leaves the paving: a box girder whose top lies just under the road surface
        /// (both ends on quay-level paving, so the road stays level) and runs onto the paving at each end, solid parapets
        /// along both edges over the open span only (they would block the approach roads on the paving), wall piers every
        /// <see cref="PierPitch"/> m down below the sea, and an abutment wall at each end closing the space under the deck
        /// against the revetment. One merged mesh; walkable.
        /// </summary>
        private void BuildBridge(Road road, Func<Vector2, bool> paved)
        {
            var open = BridgeSpan(road, paved);
            if (open == null) return;
            var (d0, d1) = DeckSpan(road, open.Value);
            var s = Surface(road);
            var heading = Mathf.Atan2(s.Along.y, s.Along.x) * Mathf.Rad2Deg;
            var rotation = ShipCoordinates.HeadingToUnity(heading);
            var top = YardLayout.QuayLevel - 0.08f;            // under the road (QuayLevel + 0.10) and the paving
            var bottom = top - GirderDepth;
            var deckWidth = road.width + 1.2f;
            var parts = new List<CombineInstance>();
            void Piece(float along, float across, float y0, float y1, Vector3 size)
            {
                var at = s.A + s.Along * along + s.Across * across;
                parts.Add(new CombineInstance
                {
                    mesh = MetricBox.Get(new Vector3(size.x, y1 - y0, size.z)),
                    transform = Matrix4x4.TRS(ShipCoordinates.YardToUnity(at.x, at.y, (y0 + y1) / 2f), rotation, Vector3.one),
                });
            }

            var length = d1 - d0;
            var mid = (d0 + d1) / 2f;
            Piece(mid, 0f, bottom, top, new Vector3(length, 0f, deckWidth));
            var (p0, p1) = open.Value;
            if (p1 - p0 > 1f)
            {
                foreach (var side in new[] { -1f, 1f })
                {
                    Piece((p0 + p1) / 2f, side * (road.width / 2f + 0.3f), top, YardLayout.QuayLevel + 1.1f, new Vector3(p1 - p0, 0f, 0.5f));
                }
            }

            var piers = Mathf.Max(1, Mathf.RoundToInt(length / PierPitch));
            for (var k = 1; k < piers; k++)
            {
                var d = d0 + length * k / piers;
                if (!paved(s.A + s.Along * d))
                {
                    Piece(d, 0f, YardLayout.SeaLevel - 4f, bottom, new Vector3(2.2f, 0f, road.width * 0.8f));
                }
            }

            // Abutments at the paving edges (where the open span starts and ends), under the deck.
            foreach (var end in new[] { Mathf.Max(p0 - 0.6f, d0 + 0.6f), Mathf.Min(p1 + 0.6f, d1 - 0.6f) })
            {
                Piece(end, 0f, YardLayout.SeaLevel - 3f, bottom, new Vector3(1.2f, 0f, deckWidth));
            }

            var mesh = new Mesh { name = "Bridge", indexFormat = UnityEngine.Rendering.IndexFormat.UInt32 };
            mesh.CombineMeshes(parts.ToArray(), true, true);
            var go = new GameObject("Bridge");
            go.transform.SetParent(transform, false);
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            go.AddComponent<MeshRenderer>().sharedMaterial = _palette.Get("concrete");
            HoverTarget.Occluder(go);
            YardWalkSurface.Mark(go);
        }

        private void Strip(string name, Vector3 position, Quaternion rotation, Vector3 size, string paint)
        {
            var strip = MetricBox.Create(name, transform, size, _palette.Get(paint));
            strip.transform.SetPositionAndRotation(position, rotation);
            var renderer = strip.GetComponent<Renderer>();
            renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
        }
    }
}
