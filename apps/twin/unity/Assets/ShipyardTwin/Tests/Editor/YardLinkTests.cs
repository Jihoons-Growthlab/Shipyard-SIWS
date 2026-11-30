using System.Linq;
using NUnit.Framework;
using UnityEngine;

namespace ShipyardTwin.Tests
{
    /// <summary>Road link between the main yard and the south lines: scenery fields, bridge deck span and the shipped plan.</summary>
    public sealed class YardLinkTests
    {
        [Test]
        public void Scenery_ReadsBridgeRoadsAndLinkPoints()
        {
            var scenery = SceneryFile.Parse(@"{""format"":""shipyard-scenery/1"",
                ""roads"":[{""x0"":0,""y0"":0,""x1"":100,""y1"":50,""width"":10,""bridge"":true},{""x0"":0,""y0"":0,""x1"":0,""y1"":30,""width"":8}],
                ""links"":[{""id"":""main-south"",""from"":""main"",""to"":""FLEET-DK"",""bridge_m"":111.8,
                           ""points"":[{""id"":""bridge-main"",""x"":0,""y"":0},{""id"":""bridge-south"",""x"":100,""y"":50}]}]}");
            Assert.IsTrue(scenery.roads[0].bridge);
            Assert.IsFalse(scenery.roads[1].bridge, "Roads without the field are ordinary roads.");
            var link = scenery.links.Single();
            Assert.AreEqual("main-south", link.id);
            Assert.AreEqual(new[] { new Vector2(0, 0), new Vector2(100, 50) }, link.Path());
            Assert.AreEqual(0, SceneryFile.Parse(@"{""format"":""shipyard-scenery/1""}").links.Length, "Older files have no links.");
        }

        [Test]
        public void BridgeSpan_CoversOpenWaterAndRunsOntoThePaving()
        {
            var road = new Road { x0 = 0, y0 = 0, x1 = 100, y1 = 0, width = 10 };
            var span = YardScenery.BridgeSpan(road, p => p.x < 20f || p.x > 80f);
            Assert.IsTrue(span.HasValue);
            Assert.AreEqual((20f, 80f), (span.Value.From, span.Value.To), "Open water between the two pavings.");
            var deck = YardScenery.DeckSpan(road, span.Value);
            Assert.AreEqual(20f - YardScenery.BridgeBearing, deck.From, 1e-4f, "The girder bears on the paving.");
            Assert.AreEqual(80f + YardScenery.BridgeBearing, deck.To, 1e-4f);
            Assert.IsNull(YardScenery.BridgeSpan(road, _ => true), "Entirely on the paving: no deck.");
            var open = YardScenery.BridgeSpan(road, _ => false).Value;
            Assert.AreEqual((-5f, 105f), YardScenery.DeckSpan(road, open), "Never past the rendered road ends.");
        }

        [Test]
        public void ShippedScenery_LinksMainYardToSouthLinesOverOneBridge()
        {
            var asset = Resources.Load<TextAsset>(YardScenery.Resource);
            Assert.IsNotNull(asset, "Run pipeline/generate_scenery.py.");
            var scenery = SceneryFile.Parse(asset.text);
            var link = scenery.links.SingleOrDefault(l => l.id == "main-south");
            Assert.IsNotNull(link, "scenery.json lists the main → south link (pipeline/generate_scenery.py).");
            Assert.AreEqual(new[] { "main-lane", "bridge-main", "bridge-south", "south-access" }, link.points.Select(p => p.id).ToArray());
            var bridge = scenery.roads.Single(r => r.bridge);
            Assert.AreEqual(new Vector2(bridge.x0, bridge.y0), link.Path()[1], "Bridge starts at the main yard end.");
            Assert.AreEqual(new Vector2(bridge.x1, bridge.y1), link.Path()[2], "Bridge lands at the south end.");

            // Every link point lies on a road centre line, and the road network joins them through the bridge.
            foreach (var p in link.Path())
            {
                Assert.Less(scenery.roads.Min(r => YardEnvironment.SegmentDistance(p, new Vector2(r.x0, r.y0), new Vector2(r.x1, r.y1))), 0.05f,
                    "Link point " + p + " is on a road.");
            }

            var routes = new DriveRoutes(scenery.roads, _ => 0f);
            var path = routes.Path(link.Path()[0], link.Path()[3]);
            foreach (var p in link.Path())
            {
                Assert.Less(path.Min(q => Vector2.Distance(p, q)), 0.5f, "The road route passes " + p + ".");
            }

            Assert.AreEqual(link.bridge_m, Vector2.Distance(link.Path()[1], link.Path()[2]), 0.1f);
            Assert.IsTrue(scenery.routes.Any(r => r.model == "truck" && r.Points().Contains(link.Path()[3])),
                "A decorative truck drives across to the south lines.");
        }
    }
}
