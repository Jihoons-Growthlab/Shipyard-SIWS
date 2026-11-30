using System.Linq;
using NUnit.Framework;
using UnityEngine;

namespace ShipyardTwin.Tests
{
    /// <summary>ERP shared spatial data and route responses in the twin (docs/spatial-routing.md).</summary>
    public sealed class YardSpatialTests
    {
        // A route response as the ERP sends it: nested "path" arrays next to the flat "path_xy" the twin reads.
        private const string RouteJson = @"{""from"":{""ref"":""place:F1"",""name"":""공장 1"",""x"":-30,""y"":0},
            ""to"":{""ref"":""stop:S2"",""name"":""정류장 2"",""x"":700,""y"":700},""at"":""08:03"",""mode"":""all"",
            ""options"":[{""mode"":""shuttle"",""label"":""도보 + 셔틀"",""fastest"":true,""depart"":""08:03"",""arrive"":""08:14"",
              ""total_min"":11.0,""distance_m"":1410.0,""walk_m"":10.0,""transfers"":0,
              ""legs"":[{""kind"":""walk"",""from"":{""ref"":""place:F1"",""name"":""공장 1"",""x"":-30,""y"":0},
                         ""to"":{""ref"":""stop:S1"",""name"":""정류장 1"",""x"":0,""y"":0},""distance_m"":10.0,""minutes"":0.1,
                         ""start"":""08:03"",""end"":""08:03"",""path"":[[-10,0],[0,0]],""path_xy"":[-10,0,0,0]},
                        {""kind"":""wait"",""at"":{""ref"":""stop:S1"",""name"":""정류장 1"",""x"":0,""y"":0},""minutes"":6.9,""start"":""08:03"",""end"":""08:10""},
                        {""kind"":""ride"",""route"":""R"",""route_name"":""순환"",""color"":""#123456"",""headsign"":""정류장 2"",
                         ""board"":{""ref"":""stop:S1"",""name"":""정류장 1"",""x"":0,""y"":0},""alight"":{""ref"":""stop:S2"",""name"":""정류장 2"",""x"":700,""y"":700},
                         ""stops"":[""S1"",""S2""],""stop_count"":1,""distance_m"":1400,""minutes"":4.0,""start"":""08:10"",""end"":""08:14"",
                         ""path"":[[0,0],[700,0],[700,700]],""path_xy"":[0,0,700,0,700,700]}],
              ""path_xy"":[-10,0,0,0,700,0,700,700]}],
            ""notes"":[]}";

        [Test]
        public void Route_ReadsLegsBesideNestedPathArrays()
        {
            var result = YardSpatial.ParseRoute(RouteJson);
            var option = result.options.Single();
            Assert.IsTrue(option.fastest);
            Assert.AreEqual(new[] { "walk", "wait", "ride" }, option.legs.Select(l => l.kind).ToArray());
            var ride = option.legs[2];
            Assert.AreEqual(3, ride.Points().Length);
            Assert.AreEqual(new Vector2(700, 700), ride.Points()[2]);
            Assert.AreEqual("정류장 2", ride.alight.name);
            Assert.AreEqual("stop:S2", result.to.@ref);
            Assert.AreEqual("도보 10 m › 대기 7분 › R 1정거장", DashboardRouteFinder.Flow(option));
        }

        [Test]
        public void Snapshot_ShipsRoadsStopsAndRoutablePlaces()
        {
            var asset = Resources.Load<TextAsset>(YardSpatial.SnapshotResource);
            Assert.IsNotNull(asset, "Resources/" + YardSpatial.SnapshotResource + " (pipeline/export_spatial.py)");
            var snapshot = YardSpatial.ParseSnapshot(asset.text);
            var spatial = snapshot.spatial_network;
            Assert.Greater(spatial.links.Length, 20);
            Assert.IsTrue(spatial.links.All(l => l.Points().Length >= 2), "Every link carries its flat path.");
            Assert.IsTrue(spatial.links.Any(l => l.NotInScenery), "The south supplement is not in the scenery and is drawn by the twin.");
            Assert.AreEqual(snapshot.shuttle_network.stops.Length, spatial.places.Count(p => p.kind == "정류장"));
            Assert.IsTrue(spatial.places.Where(p => p.kind == "정류장").All(p => p.routable), "Every stop is tied to a road.");
            Assert.IsTrue(snapshot.shuttle_network.routes.SelectMany(r => r.legs).All(l => l.path_source == "야드 도로" && l.path_xy.Length >= 4));
        }

        [Test]
        public void Search_PutsStopsFirstAndMatchesIds()
        {
            var places = new[]
            {
                new SpatialPlace { @ref = "place:GY-PIER", kind = "시설", id = "GY-PIER", name = "J안벽", category = "안벽" },
                new SpatialPlace { @ref = "stop:MAIN-PIER", kind = "정류장", id = "MAIN-PIER", name = "J안벽" },
                new SpatialPlace { @ref = "place:GY-FAB", kind = "시설", id = "GY-FAB", name = "강재 가공공장" },
            };
            Assert.AreEqual(new[] { "stop:MAIN-PIER", "place:GY-PIER" }, YardSpatial.Search(places, "안벽").Select(p => p.@ref).ToArray());
            Assert.AreEqual("place:GY-FAB", YardSpatial.Search(places, "gy-fab").Single().@ref);
            Assert.IsEmpty(YardSpatial.Search(places, "  "));
            Assert.AreEqual("J안벽 정류장", places[1].Label);
            Assert.AreEqual("xy:12.3,-4.0", YardSpatial.PointRef(new Vector2(12.34f, -4f)));
        }

        [Test]
        public void Ribbon_FacesUpOnTheQuayAndCutsDashes()
        {
            var path = new[] { new Vector2(0, 0), new Vector2(20, 0), new Vector2(20, 20) };
            var solid = YardSpatialView.RibbonMesh(path, 2f, 0f, 0f, 12.35f);
            Assert.AreEqual(8, solid.vertexCount);
            Assert.IsTrue(solid.normals.All(n => n.y > 0.99f), "Seen from above, like the roads.");
            Assert.IsTrue(solid.vertices.All(v => Mathf.Approximately(v.y, 12.35f)));
            Assert.AreEqual(20f, solid.bounds.max.z, 0.01f, "Yard y is Unity z.");
            var dashed = YardSpatialView.RibbonMesh(path, 1f, 2.5f, 3.5f, 12f);
            // 6 m periods carried round the corner: 0, 6, 12, 18–20 | 20–20.5, 24, 30, 36 m → 8 quads.
            Assert.AreEqual(8 * 4, dashed.vertexCount);
        }

        [Test]
        public void RoadAt_FindsTheNearestLinkDirection()
        {
            var links = new[]
            {
                new SpatialLink { width_m = 10, path_xy = new[] { 0f, 0f, 100f, 0f } },
                new SpatialLink { width_m = 7, path_xy = new[] { 0f, 50f, 0f, 150f } },
            };
            var (along, width) = YardSpatialView.RoadAt(new Vector2(3, 120), links);
            Assert.AreEqual(Vector2.up, along);
            Assert.AreEqual(7f, width);
        }
    }
}
