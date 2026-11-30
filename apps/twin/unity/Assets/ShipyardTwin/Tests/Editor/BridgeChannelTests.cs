using System.Collections.Generic;
using NUnit.Framework;
using UnityEngine;

namespace ShipyardTwin.Tests
{
    public sealed class BridgeChannelTests
    {
        [Test]
        public void UnderBridge_LowersGroundAlongTheSpanOnly()
        {
            var bridges = new List<(Vector2 A, Vector2 B, float Half)> { (new Vector2(0f, 0f), new Vector2(0f, 200f), 5f) };
            var quay = YardLayout.QuayLevel - 0.3f;
            // Under the deck: below the sea plane, so the bay imagery never covers the road.
            Assert.Less(SatelliteGround.UnderBridge(bridges, new Vector2(0f, 100f), quay), YardLayout.SeaLevel);
            Assert.Less(SatelliteGround.UnderBridge(bridges, new Vector2(5f + SatelliteGround.BridgeChannel, 100f), quay), YardLayout.SeaLevel);
            // Far to the side and past the ends (on the paving): unchanged.
            var side = 5f + SatelliteGround.BridgeChannel + SatelliteGround.BridgeChannelSlope + 1f;
            Assert.AreEqual(quay, SatelliteGround.UnderBridge(bridges, new Vector2(side, 100f), quay), 1e-4f);
            Assert.AreEqual(quay, SatelliteGround.UnderBridge(bridges, new Vector2(0f, -10f), quay), 1e-4f);
            // Never raises deep seabed.
            Assert.AreEqual(-10f, SatelliteGround.UnderBridge(bridges, new Vector2(0f, 100f), -10f), 1e-4f);
        }

        [Test]
        public void BridgeRoads_ReadFromScenery()
        {
            Assert.IsNotEmpty(SatelliteGround.BridgeRoads());
        }
    }
}
