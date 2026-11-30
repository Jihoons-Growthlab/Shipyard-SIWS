using NUnit.Framework;

namespace ShipyardTwin.Tests
{
    /// <summary>Loose jamo from the WebGL player join into syllables in the route finder fields.</summary>
    public sealed class HangulComposerTests
    {
        [TestCase("ㅇㅏㄴ", "안")]
        [TestCase("ㄱㅏㅇㅈㅐ", "강재")]
        [TestCase("ㅎㅜㅍㅏㄴ ㅊㅏㅇㄱㅗ", "후판 창고")]
        [TestCase("ㅈㅓㅇㄹㅠㅈㅏㅇ", "정류장")]
        [TestCase("ㄷㅗㄱㅡ", "도그")]          // a final moves on when a vowel follows
        [TestCase("ㄷㅏㄹㄱㅇㅡㄴ", "닭은")]      // a cluster final keeps its first consonant
        [TestCase("ㄱㅗㅏㄴ", "관")]            // compound vowel
        [TestCase("ㅇㅜㅣ", "위")]
        [TestCase("1ㄷㅗㅋㅡ", "1도크")]
        [TestCase("안ㄴㅕㅇ", "안녕")]           // an IME syllable followed by loose jamo
        [TestCase("아ㄴ", "안")]
        [TestCase("ㅋㅋ", "ㅋㅋ")]
        [TestCase("4·5도크", "4·5도크")]
        [TestCase("", "")]
        public void JoinsJamoIntoSyllables(string typed, string expected) =>
            Assert.AreEqual(expected, HangulComposer.Compose(typed));
    }
}
