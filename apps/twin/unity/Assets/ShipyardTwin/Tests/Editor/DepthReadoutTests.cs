using NUnit.Framework;

namespace ShipyardTwin.Tests
{
    /// <summary>Depth readout in the hover tooltip while the depth map is on: value, exposed ground and datum.</summary>
    public sealed class DepthReadoutTests
    {
        [Test]
        public void DepthLinesShowMetresAndDatum()
        {
            var (kind, title, detail) = HoverTooltipView.DepthLines(7.43f, "기준면 미확인");
            Assert.AreEqual("수심", kind);
            Assert.AreEqual("7.4 m", title);
            Assert.AreEqual("실측 격자 보간 · 기준면 미확인", detail);
        }

        [Test]
        public void NegativeDepthIsExposedGround()
        {
            Assert.AreEqual("노출 0.2 m", HoverTooltipView.DepthLines(-0.15f, null).Title);
            Assert.AreEqual("실측 격자 보간", HoverTooltipView.DepthLines(-0.15f, null).Detail);
        }

        [Test]
        public void NoDepthWithoutTheDepthMap()
        {
            Assert.IsTrue(float.IsNaN(HoverTooltipView.PickDepth(null, UnityEngine.Vector2.zero)));
        }
    }
}
