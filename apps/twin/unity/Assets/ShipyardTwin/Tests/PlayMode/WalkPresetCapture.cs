using System;
using System.Collections;
using System.IO;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace ShipyardTwin.Tests
{
    /// <summary>
    /// Records the walk presets moving through the generated yard as PNG frames (for review GIFs). Runs only when the
    /// SIWS_WALK_CAPTURE environment variable names an output folder, and needs a graphics device (no -nographics).
    /// Per preset: stand, walk, run (fast pace), turn, stop — driven through the rig like the joystick, framed by a
    /// three-quarter camera that follows the root, plus the rig's own follow camera for the 사원.
    /// </summary>
    public sealed class WalkPresetCapture
    {
        private const int Width = 560, Height = 315, Fps = 15;

        [UnityTest, Timeout(600000)]
        public IEnumerator CapturePresets()
        {
            var output = Environment.GetEnvironmentVariable("SIWS_WALK_CAPTURE");
            if (string.IsNullOrEmpty(output)) Assert.Ignore("Set SIWS_WALK_CAPTURE to a folder to record frames.");
            if (SystemInfo.graphicsDeviceType == UnityEngine.Rendering.GraphicsDeviceType.Null) Assert.Ignore("Needs graphics.");
            Directory.CreateDirectory(output);

            ShipyardTwinBootstrap.AsOfOverride = "2026-11-17";
            SceneManager.LoadScene("ShipyardTwin");
            OrbitCameraRig rig = null;
            ShipView ship = null;
            var deadline = Time.realtimeSinceStartup + 90f;
            while (Time.realtimeSinceStartup < deadline && (ship == null || !ship.Ready || rig == null))
            {
                yield return null;
                ship = UnityEngine.Object.FindFirstObjectByType<ShipView>();
                rig = UnityEngine.Object.FindFirstObjectByType<OrbitCameraRig>();
            }

            Assert.IsTrue(ship != null && ship.Ready && rig != null);
            Assert.IsTrue(rig.SetWalking(true));
            var root = GameObject.Find(WalkWorkerView.BodyRootName).transform;
            var texture = new RenderTexture(Width, Height, 24) { antiAliasing = 4 };
            var readback = new Texture2D(Width, Height, TextureFormat.RGB24, false);
            var view = new GameObject("CaptureCamera").AddComponent<Camera>();
            view.CopyFrom(Camera.main);
            view.enabled = false;
            view.fieldOfView = 40f;
            view.nearClipPlane = 0.1f;
            view.targetTexture = texture;

            foreach (var avatar in new[] { WalkAvatar.Worker, WalkAvatar.Steward, WalkAvatar.Master })
            {
                rig.SetWalkAvatar(avatar);
                var folder = Path.Combine(output, avatar.ToString());
                Directory.CreateDirectory(folder);
                var distance = avatar == WalkAvatar.Master ? 9.5f : avatar == WalkAvatar.Steward ? 4.6f : 3.8f;
                var aim = avatar == WalkAvatar.Master ? 1.1f : 0.8f;
                var frame = 0;
                var next = 0f;
                var start = Time.realtimeSinceStartup;
                var smooth = root.position;
                var smoothYaw = root.eulerAngles.y;
                // (seconds, joystick): stand, walk (3/4 push), run (full push), turn while running, walk, stop.
                var script = new (float until, Vector2 input)[]
                {
                    (1.0f, Vector2.zero),
                    (3.4f, Vector2.up * 0.75f),
                    (5.6f, Vector2.up),
                    (7.2f, new Vector2(0.8f, 0.6f)),
                    (8.4f, Vector2.up * 0.75f),
                    (10.2f, Vector2.zero),
                };
                var step = 0;
                while (step < script.Length)
                {
                    var t = Time.realtimeSinceStartup - start;
                    while (step < script.Length && t > script[step].until) step++;
                    if (step >= script.Length) break;
                    rig.SetWalkInput(script[step].input);
                    yield return null;
                    var k = 1f - Mathf.Exp(-3f * Time.unscaledDeltaTime);
                    smooth = Vector3.Lerp(smooth, root.position, k);
                    smoothYaw = Mathf.LerpAngle(smoothYaw, root.eulerAngles.y, k);
                    if (t < next) continue;
                    next += 1f / Fps;
                    // Three-quarter view from the front-right (55° off the heading), following the walker.
                    var orbit = Quaternion.Euler(0f, smoothYaw + 55f, 0f);
                    var target = smooth + Vector3.up * aim + Quaternion.Euler(0f, smoothYaw, 0f) * Vector3.back * (avatar == WalkAvatar.Master ? 1.4f : 0f);
                    view.transform.position = target + orbit * Vector3.forward * distance + Vector3.up * distance * 0.32f;
                    view.transform.LookAt(target);
                    view.Render();
                    Save(texture, readback, Path.Combine(folder, $"f{frame++:000}.png"));
                    if (avatar == WalkAvatar.Worker && frame % 1 == 0)
                    {
                        // The player's own follow camera, for the same moment.
                        var follow = Camera.main;
                        var previous = follow.targetTexture;
                        follow.targetTexture = texture;
                        follow.Render();
                        follow.targetTexture = previous;
                        Directory.CreateDirectory(Path.Combine(output, "Follow"));
                        Save(texture, readback, Path.Combine(output, "Follow", $"f{frame - 1:000}.png"));
                    }
                }

                rig.SetWalkInput(Vector2.zero);
            }

            Assert.IsTrue(rig.SetWalking(false));
            UnityEngine.Object.Destroy(view.gameObject);
            texture.Release();
        }

        private static void Save(RenderTexture texture, Texture2D readback, string path)
        {
            var active = RenderTexture.active;
            RenderTexture.active = texture;
            readback.ReadPixels(new Rect(0, 0, Width, Height), 0, 0);
            readback.Apply(false);
            RenderTexture.active = active;
            File.WriteAllBytes(path, readback.EncodeToPNG());
        }
    }
}
