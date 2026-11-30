using System.Text;
using UnityEngine.UIElements;

namespace ShipyardTwin
{
    /// <summary>
    /// Joins loose Hangul jamo into syllables ("ㅇㅏㄴ" → "안"). The WebGL player has no IME composition, so typing Korean
    /// in a UI Toolkit text field yields one compatibility jamo per key; the macOS IME already sends syllables, which this
    /// leaves as they are. Rules of the 2-beolsik keyboard: compound vowels (ㅗ+ㅏ=ㅘ), compound finals (ㄹ+ㄱ=ㄺ), and a final
    /// consonant moving on to the next syllable when a vowel follows ("안"+"ㅏ" → "아나").
    /// </summary>
    public static class HangulComposer
    {
        private const string Initials = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
        private const string Medials = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ";
        private const string Finals = "\0ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ";
        private const char First = '가', Last = '힣';

        private static readonly string[] Vowels = { "ㅗㅏㅘ", "ㅗㅐㅙ", "ㅗㅣㅚ", "ㅜㅓㅝ", "ㅜㅔㅞ", "ㅜㅣㅟ", "ㅡㅣㅢ" };
        private static readonly string[] Clusters = { "ㄱㅅㄳ", "ㄴㅈㄵ", "ㄴㅎㄶ", "ㄹㄱㄺ", "ㄹㅁㄻ", "ㄹㅂㄼ", "ㄹㅅㄽ", "ㄹㅌㄾ", "ㄹㅍㄿ", "ㄹㅎㅀ", "ㅂㅅㅄ" };

        /// <summary>
        /// Composes the field's new text in place (no second change event) and returns it; the caret goes to the same
        /// place counted from the end, so typing at the end keeps typing at the end.
        /// </summary>
        public static string Apply(TextField field, string text)
        {
            var composed = Compose(text);
            if (composed == text) return text;
            var fromEnd = text.Length - field.cursorIndex;
            field.SetValueWithoutNotify(composed);
            var caret = System.Math.Max(0, System.Math.Min(composed.Length, composed.Length - fromEnd));
            field.schedule.Execute(() => field.SelectRange(caret, caret));
            return composed;
        }

        public static string Compose(string text)
        {
            if (string.IsNullOrEmpty(text) || !HasJamo(text)) return text;
            var output = new StringBuilder(text.Length);
            char initial = '\0', medial = '\0', final = '\0';

            void Flush()
            {
                if (initial != '\0' && medial != '\0')
                    output.Append((char)(First + (Initials.IndexOf(initial) * 21 + Medials.IndexOf(medial)) * 28 + Finals.IndexOf(final)));
                else
                {
                    if (initial != '\0') output.Append(initial);
                    if (medial != '\0') output.Append(medial);
                }

                initial = medial = final = '\0';
            }

            foreach (var c in text)
            {
                if (c >= First && c <= Last)
                {
                    // A syllable stays open so loose jamo typed after it can join it.
                    Flush();
                    var index = c - First;
                    initial = Initials[index / (21 * 28)];
                    medial = Medials[index / 28 % 21];
                    final = Finals[index % 28];
                }
                else if (Medials.IndexOf(c) >= 0)
                {
                    if (initial != '\0' && medial != '\0' && final != '\0')
                    {
                        // The final moves on: a cluster gives its second consonant, a single final goes whole.
                        var moving = final;
                        var kept = '\0';
                        foreach (var cluster in Clusters)
                            if (cluster[2] == final) { kept = cluster[0]; moving = cluster[1]; }
                        final = kept;
                        Flush();
                        initial = moving;
                        medial = c;
                    }
                    else if (medial != '\0' && Join(Vowels, medial, c) is char vowel && vowel != '\0')
                        medial = vowel;
                    else if (initial != '\0' && medial == '\0')
                        medial = c;
                    else
                    {
                        Flush();
                        medial = c;
                    }
                }
                else if (Initials.IndexOf(c) >= 0 || Finals.IndexOf(c) > 0)
                {
                    if (initial != '\0' && medial != '\0' && final == '\0' && Finals.IndexOf(c) > 0)
                        final = c;
                    else if (initial != '\0' && medial != '\0' && final != '\0' && Join(Clusters, final, c) is char cluster && cluster != '\0')
                        final = cluster;
                    else
                    {
                        Flush();
                        if (Initials.IndexOf(c) >= 0) initial = c;
                        else output.Append(c);   // a cluster letter typed on its own (ㄳ) stays as it is
                    }
                }
                else
                {
                    Flush();
                    output.Append(c);
                }
            }

            Flush();
            return output.ToString();
        }

        private static bool HasJamo(string text)
        {
            foreach (var c in text)
                if (c >= 'ㄱ' && c <= 'ㅣ') return true;
            return false;
        }

        private static char Join(string[] table, char a, char b)
        {
            foreach (var row in table)
                if (row[0] == a && row[1] == b) return row[2];
            return '\0';
        }
    }
}
