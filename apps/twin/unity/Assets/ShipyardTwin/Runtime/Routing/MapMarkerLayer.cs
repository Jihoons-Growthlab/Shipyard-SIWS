using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UIElements;

namespace ShipyardTwin
{
    /// <summary>
    /// Screen-space map markers of the route finder, drawn in the dashboard panel above the 3D yard: origin and
    /// destination pins (blue with a pulse, coral with a bounce), bus-stop chips with names and route badges, a marker
    /// over every shuttle bus (route colour, heading arrow, vehicle and route, state dot) and the traveller's position.
    /// Each frame they are projected from their world points (fixed size whatever the zoom, hidden behind the camera or
    /// off screen) and moved with a transform only, so no layout pass runs. Stop and bus details show by zoom level;
    /// labels that would overlap a pin or an earlier label are hidden. Markers are reused, never rebuilt per frame.
    /// </summary>
    public sealed class MapMarkerLayer
    {
        public static readonly Color Origin = new Color(.18f, .5f, .9f), Destination = new Color(.94f, .36f, .3f);

        public event Action<string> StopClicked;
        public event Action<string> BusClicked;

        public VisualElement Root { get; }
        public bool ShowStops = true, ShowBuses = true;
        public HashSet<string> RouteStops { get; } = new HashSet<string>();
        public HashSet<string> RouteBuses { get; } = new HashSet<string>();

        private readonly Dictionary<string, Marker> _stops = new Dictionary<string, Marker>();
        private readonly Dictionary<string, Marker> _buses = new Dictionary<string, Marker>();
        private readonly Marker _origin, _destination, _me;
        private readonly List<Rect> _taken = new List<Rect>();

        private sealed class Marker
        {
            public VisualElement Root, Body, Label, Arrow, Dot, Pulse;
            public Label Title, Sub;
            public Vector3 World;
            public bool Has;
            public float Born;
            public bool Bounce;
        }

        public MapMarkerLayer(VisualElement parent)
        {
            Root = new VisualElement { name = "map-markers", pickingMode = PickingMode.Ignore };
            Root.style.position = Position.Absolute;
            Root.style.left = Root.style.top = Root.style.right = Root.style.bottom = 0;
            parent.Insert(0, Root);   // under every dashboard panel, over the 3D view
            _origin = Pin("출발", Origin, "walk", pulse: true);
            _destination = Pin("도착", Destination, "map", pulse: false);
            _destination.Bounce = true;
            _me = Dot();
        }

        // ------------------------------------------------------------------ building

        private static VisualElement Box(VisualElement parent, float w, float h, Color colour, float radius)
        {
            var e = new VisualElement { pickingMode = PickingMode.Ignore };
            var s = e.style;
            s.position = Position.Absolute;
            s.width = w;
            s.height = h;
            s.backgroundColor = colour;
            s.borderTopLeftRadius = s.borderTopRightRadius = s.borderBottomLeftRadius = s.borderBottomRightRadius = radius;
            parent?.Add(e);
            return e;
        }

        private static void Border(VisualElement e, float width, Color colour)
        {
            var s = e.style;
            s.borderTopWidth = s.borderBottomWidth = s.borderLeftWidth = s.borderRightWidth = width;
            s.borderTopColor = s.borderBottomColor = s.borderLeftColor = s.borderRightColor = colour;
        }

        private Marker Pin(string text, Color colour, string glyph, bool pulse)
        {
            // Anchor (0,0) is the ground point: the pin stands on it, tail down.
            var root = Box(Root, 0, 0, Color.clear, 0);
            root.style.display = DisplayStyle.None;
            var m = new Marker { Root = root };
            if (pulse)
            {
                m.Pulse = Box(root, 40, 40, new Color(colour.r, colour.g, colour.b, .0f), 20);
                Border(m.Pulse, 3, colour);
                m.Pulse.style.left = -20;
                m.Pulse.style.top = -20;
            }

            var shadow = Box(root, 22, 8, new Color(0, 0, 0, .35f), 11);
            shadow.style.left = -11;
            shadow.style.top = -4;
            m.Body = Box(root, 0, 0, Color.clear, 0);
            var tail = Box(m.Body, 14, 14, colour, 2);
            tail.style.left = -7;
            tail.style.top = -15;
            tail.style.rotate = new Rotate(45);
            var head = Box(m.Body, 52, 36, colour, 18);
            head.style.left = -26;
            head.style.top = -46;
            Border(head, 2.5f, Color.white);
            head.style.flexDirection = FlexDirection.Row;
            head.style.alignItems = Align.Center;
            head.style.justifyContent = Justify.Center;
            var icon = new DashboardIcon { Glyph = glyph, pickingMode = PickingMode.Ignore };
            icon.style.width = icon.style.height = 14;
            icon.style.color = Color.white;
            head.Add(icon);
            var label = new Label(text) { pickingMode = PickingMode.Ignore };
            label.style.color = Color.white;
            label.style.fontSize = 12;
            label.style.unityFontStyleAndWeight = FontStyle.Bold;
            label.style.marginLeft = 2;
            label.style.paddingLeft = label.style.paddingRight = 0;
            head.Add(label);
            return m;
        }

        private Marker Dot()
        {
            var root = Box(Root, 0, 0, Color.clear, 0);
            root.style.display = DisplayStyle.None;
            var m = new Marker { Root = root };
            m.Pulse = Box(root, 26, 26, new Color(.17f, .61f, .88f, .35f), 13);
            m.Pulse.style.left = m.Pulse.style.top = -13;
            var dot = Box(root, 16, 16, new Color(.17f, .61f, .88f), 8);
            Border(dot, 3, Color.white);
            dot.style.left = dot.style.top = -8;
            return m;
        }

        private static readonly Color SignBlue = new Color(.11f, .37f, .72f), SignOnRoute = new Color(1f, .74f, .2f);

        /// <summary>
        /// A bus pictogram (front view: body, windscreen, headlights, wheels) built from boxes, so it reads as a bus at
        /// any size without a font or icon asset. `size` is the square it fills.
        /// </summary>
        public static VisualElement BusPictogram(float size, Color body, Color glass)
        {
            var box = new VisualElement { pickingMode = PickingMode.Ignore };
            box.style.width = box.style.height = size;
            var u = size / 24f;
            Part(box, 4, 2, 16, 17, body, 3.2f * u, u);
            Part(box, 6, 4.5f, 12, 6.5f, glass, 1.2f * u, u);
            Part(box, 6.5f, 13, 2.6f, 2.2f, glass, 1.1f * u, u);
            Part(box, 14.9f, 13, 2.6f, 2.2f, glass, 1.1f * u, u);
            Part(box, 6, 19, 3.4f, 3.2f, body, .8f * u, u);
            Part(box, 14.6f, 19, 3.4f, 3.2f, body, .8f * u, u);
            return box;
        }

        private static void Part(VisualElement parent, float x, float y, float w, float h, Color colour, float radius, float u)
        {
            var e = Box(parent, w * u, h * u, colour, radius);
            e.style.left = x * u;
            e.style.top = y * u;
        }

        /// <summary>
        /// A bus-stop sign like the ones by the road: a round blue sign with a white bus on a grey pole, standing on
        /// the stop point (shadow at the foot). The sign is the click target.
        /// </summary>
        private Marker StopMarker(string id)
        {
            var root = Box(Root, 0, 0, Color.clear, 0);
            var m = new Marker { Root = root };
            var foot = Box(root, 12, 5, new Color(0, 0, 0, .35f), 6);
            foot.style.left = -6;
            foot.style.top = -2.5f;
            var pole = Box(root, 3, 18, new Color(.55f, .6f, .66f), 1);
            pole.style.left = -1.5f;
            pole.style.top = -18;
            Border(pole, .5f, new Color(.2f, .24f, .28f));
            var chip = Box(root, 26, 26, SignBlue, 13);
            chip.pickingMode = PickingMode.Position;
            chip.style.left = -13;
            chip.style.top = -42;
            Border(chip, 2, Color.white);
            chip.style.alignItems = Align.Center;
            chip.style.justifyContent = Justify.Center;
            chip.Add(BusPictogram(17, Color.white, SignBlue));
            chip.RegisterCallback<ClickEvent>(e => { StopClicked?.Invoke(id); e.StopPropagation(); });
            m.Body = chip;
            m.Label = Box(root, 0, 0, new Color(1, 1, 1, .95f), 6);
            m.Label.style.width = StyleKeyword.Auto;
            m.Label.style.height = StyleKeyword.Auto;
            m.Label.style.left = 16;
            m.Label.style.top = -40;
            m.Label.style.paddingLeft = m.Label.style.paddingRight = 6;
            m.Label.style.paddingTop = m.Label.style.paddingBottom = 2;
            m.Label.style.flexDirection = FlexDirection.Row;
            m.Label.style.alignItems = Align.Center;
            m.Title = new Label { pickingMode = PickingMode.Ignore };
            m.Title.style.color = new Color(.08f, .17f, .24f);
            m.Title.style.fontSize = 11;
            m.Title.style.unityFontStyleAndWeight = FontStyle.Bold;
            m.Title.style.paddingLeft = m.Title.style.paddingRight = 0;
            m.Label.Add(m.Title);
            m.Sub = new Label { pickingMode = PickingMode.Ignore };   // route badges live in this row
            m.Sub.style.display = DisplayStyle.None;
            m.Label.Add(m.Sub);
            return m;
        }

        public void SetStopRoutes(string id, string name, IEnumerable<(string Id, Color Colour)> routes)
        {
            if (!_stops.TryGetValue(id, out var m)) _stops[id] = m = StopMarker(id);
            m.Title.text = name;
            var row = m.Label;
            for (var i = row.childCount - 1; i >= 2; i--) row.RemoveAt(i);
            foreach (var (routeId, colour) in routes)
            {
                var badge = new Label(routeId) { pickingMode = PickingMode.Ignore };
                var s = badge.style;
                s.backgroundColor = colour;
                s.color = Color.white;
                s.fontSize = 10;
                s.unityFontStyleAndWeight = FontStyle.Bold;
                s.marginLeft = 4;
                s.paddingLeft = s.paddingRight = 4;
                s.paddingTop = s.paddingBottom = 0;
                s.borderTopLeftRadius = s.borderTopRightRadius = s.borderBottomLeftRadius = s.borderBottomRightRadius = 4;
                row.Add(badge);
            }
        }

        private Marker BusMarker(string id)
        {
            var root = Box(Root, 0, 0, Color.clear, 0);
            var m = new Marker { Root = root };
            var pill = Box(root, 0, 0, new Color(.05f, .12f, .18f, .9f), 13);
            pill.pickingMode = PickingMode.Position;
            pill.style.width = StyleKeyword.Auto;
            pill.style.height = 26;
            pill.style.left = -13;
            pill.style.top = -13;
            pill.style.paddingRight = 8;
            pill.style.flexDirection = FlexDirection.Row;
            pill.style.alignItems = Align.Center;
            Border(pill, 1.5f, new Color(1, 1, 1, .85f));
            pill.RegisterCallback<ClickEvent>(e => { BusClicked?.Invoke(id); e.StopPropagation(); });
            var disc = Box(pill, 23, 23, Color.gray, 11.5f);
            disc.style.position = Position.Relative;
            disc.style.alignItems = Align.Center;
            disc.style.justifyContent = Justify.Center;
            m.Arrow = new Label("▲") { pickingMode = PickingMode.Ignore };
            m.Arrow.style.color = Color.white;
            m.Arrow.style.fontSize = 11;
            m.Arrow.style.paddingLeft = m.Arrow.style.paddingRight = m.Arrow.style.paddingTop = m.Arrow.style.paddingBottom = 0;
            m.Arrow.style.unityTextAlign = TextAnchor.MiddleCenter;
            disc.Add(m.Arrow);
            m.Dot = Box(pill, 8, 8, Color.green, 4);
            m.Dot.style.position = Position.Relative;
            m.Dot.style.marginLeft = 6;
            m.Title = new Label { pickingMode = PickingMode.Ignore };
            m.Title.style.color = Color.white;
            m.Title.style.fontSize = 11;
            m.Title.style.unityFontStyleAndWeight = FontStyle.Bold;
            m.Title.style.paddingLeft = 4;
            m.Title.style.paddingRight = 0;
            pill.Add(m.Title);
            m.Body = pill;
            m.Label = disc;
            return m;
        }

        // ------------------------------------------------------------------ state

        public enum RouteIcon { Walk, Bus, Board, Alight, Transfer }

        private readonly List<Marker> _routeIcons = new List<Marker>();

        /// <summary>
        /// The route's own icons, rebuilt only when the route changes: a walking figure in a blue circle along walking
        /// legs, a bus in a route-coloured circle on each ride (with route and stop count), and tags where to get on,
        /// get off or change buses.
        /// </summary>
        public void SetRouteIcons(IEnumerable<(RouteIcon Kind, Vector3 World, string Text, Color Colour)> icons)
        {
            foreach (var m in _routeIcons) m.Root.RemoveFromHierarchy();
            _routeIcons.Clear();
            foreach (var (kind, world, text, colour) in icons)
            {
                var m = kind == RouteIcon.Walk ? Circle(26, Color.white, new Color(.12f, .44f, .88f), "walk", new Color(.12f, .44f, .88f))
                    : kind == RouteIcon.Bus ? Circle(32, colour, Color.white, "bus", Color.white)
                    : Tag(kind == RouteIcon.Transfer ? new Color(1f, .74f, .2f) : kind == RouteIcon.Alight ? new Color(.13f, .19f, .25f) : colour,
                        kind == RouteIcon.Transfer ? new Color(.2f, .13f, 0f) : Color.white);
                if (!string.IsNullOrEmpty(text) && m.Title != null) m.Title.text = text;
                m.World = world;
                m.Has = true;
                m.Bounce = kind >= RouteIcon.Board;   // tags take priority over the circles
                m.Born = Time.unscaledTime;
                _routeIcons.Add(m);
            }
        }

        private Marker Circle(float size, Color fill, Color edge, string glyph, Color glyphColour)
        {
            var root = Box(Root, 0, 0, Color.clear, 0);
            var m = new Marker { Root = root };
            var disc = Box(root, size, size, fill, size / 2f);
            disc.style.left = disc.style.top = -size / 2f;
            Border(disc, 2.5f, edge);
            disc.style.alignItems = Align.Center;
            disc.style.justifyContent = Justify.Center;
            if (glyph == "bus") disc.Add(BusPictogram(size * .62f, glyphColour, fill));
            else
            {
                var icon = new DashboardIcon { Glyph = glyph, pickingMode = PickingMode.Ignore };
                icon.style.width = icon.style.height = size * .56f;
                icon.style.color = glyphColour;
                disc.Add(icon);
            }

            m.Body = disc;
            if (glyph == "bus")
            {
                // The ride's caption beside the bus circle ("B · 2정거장").
                m.Label = Box(root, 0, 0, fill, 9);
                m.Label.style.width = StyleKeyword.Auto;
                m.Label.style.height = StyleKeyword.Auto;
                m.Label.style.left = size / 2f + 2;
                m.Label.style.top = -10;
                m.Label.style.paddingLeft = m.Label.style.paddingRight = 7;
                Border(m.Label, 1.5f, Color.white);
                m.Title = new Label { pickingMode = PickingMode.Ignore };
                m.Title.style.color = Color.white;
                m.Title.style.fontSize = 11;
                m.Title.style.unityFontStyleAndWeight = FontStyle.Bold;
                m.Title.style.paddingLeft = m.Title.style.paddingRight = m.Title.style.paddingTop = m.Title.style.paddingBottom = 0;
                m.Label.Add(m.Title);
            }

            return m;
        }

        private Marker Tag(Color fill, Color text)
        {
            var root = Box(Root, 0, 0, Color.clear, 0);
            var m = new Marker { Root = root };
            var dot = Box(root, 12, 12, Color.white, 6);
            dot.style.left = dot.style.top = -6;
            Border(dot, 3, fill);
            var stem = Box(root, 2, 12, fill, 1);
            stem.style.left = -1;
            stem.style.top = -18;
            m.Body = Box(root, 0, 0, fill, 10);
            m.Body.style.width = StyleKeyword.Auto;
            m.Body.style.height = StyleKeyword.Auto;
            m.Body.style.top = -40;
            m.Body.style.paddingLeft = m.Body.style.paddingRight = 8;
            m.Body.style.paddingTop = m.Body.style.paddingBottom = 2;
            Border(m.Body, 1.5f, Color.white);
            m.Title = new Label { pickingMode = PickingMode.Ignore };
            m.Title.style.color = text;
            m.Title.style.fontSize = 12;
            m.Title.style.unityFontStyleAndWeight = FontStyle.Bold;
            m.Title.style.paddingLeft = m.Title.style.paddingRight = m.Title.style.paddingTop = m.Title.style.paddingBottom = 0;
            m.Body.Add(m.Title);
            return m;
        }

        private void PlaceRouteIcons(Camera camera)
        {
            // Tags first (where to get on, off or change), then the bus circles, then the walking figures.
            for (var pass = 0; pass < 3; pass++)
            {
                foreach (var m in _routeIcons)
                {
                    var tag = m.Bounce;
                    var bus = !tag && m.Label != null;
                    if ((tag ? 0 : bus ? 1 : 2) != pass) continue;
                    if (!Place(camera, m, Vector2.zero, out var at)) continue;
                    var width = tag ? m.Title.text.Length * 11 + 18 : bus ? 34 + m.Title.text.Length * 8 + 16 : 26;
                    var rect = tag ? new Rect(at.x - width / 2f, at.y - 42, width, 24) : new Rect(at.x - 16, at.y - 16, width, 32);
                    if (tag)
                    {
                        // The tag centres over its point; a bit of space from the pins.
                        m.Body.style.left = -width / 2f;
                        Claim(rect);
                        continue;
                    }

                    var free = !Overlaps(rect);
                    m.Root.style.display = free ? DisplayStyle.Flex : DisplayStyle.None;
                    if (free) Claim(rect);
                }
            }
        }

        // ------------------------------------------------------------------ traveller along the route

        private sealed class JourneyLeg
        {
            public Vector3[] Points;
            public float[] Along;   // cumulative metres at each point
            public float Length, Seconds;
            public bool Ride;
            public Color Colour;
        }

        private readonly List<JourneyLeg> _journey = new List<JourneyLeg>();
        private Marker _walker, _rider;
        private float _journeySeconds, _journeyBorn;
        private const float EndPause = .8f;

        /// <summary>
        /// One icon that goes along the route and back: a walking figure on walking legs, a bus circle in the route
        /// colour on rides. Each leg takes time by its length with a floor, so a short walk is still seen.
        /// </summary>
        public void SetJourney(IEnumerable<(Vector3[] Points, bool Ride, Color Colour)> legs)
        {
            _journey.Clear();
            foreach (var (points, ride, colour) in legs)
            {
                if (points == null || points.Length < 2) continue;
                var along = new float[points.Length];
                for (var i = 1; i < points.Length; i++) along[i] = along[i - 1] + Vector3.Distance(points[i - 1], points[i]);
                _journey.Add(new JourneyLeg { Points = points, Along = along, Length = along[^1], Ride = ride, Colour = colour });
            }

            var total = 0f;
            foreach (var leg in _journey) total += leg.Length;
            var pace = Mathf.Max(total / 9f, 1f);   // the whole route in about nine seconds
            _journeySeconds = 0f;
            foreach (var leg in _journey) _journeySeconds += leg.Seconds = Mathf.Max(1.6f, leg.Length / pace);
            _journeyBorn = Time.unscaledTime;
            _walker ??= Circle(30, Color.white, new Color(.12f, .44f, .88f), "walk", new Color(.12f, .44f, .88f));
            _rider ??= Circle(34, Color.gray, Color.white, "bus", Color.white);
            if (_rider.Label != null) _rider.Label.style.display = DisplayStyle.None;
            _walker.Has = _rider.Has = false;
            _walker.Root.BringToFront();   // above the stop signs and tags
            _rider.Root.BringToFront();
        }

        private void PlaceJourney(Camera camera)
        {
            if (_walker == null) return;
            _walker.Has = _rider.Has = false;
            if (_journey.Count > 0 && _journeySeconds > 0f)
            {
                // Out, pause, back, pause.
                var cycle = 2f * (_journeySeconds + EndPause);
                var t = (Time.unscaledTime - _journeyBorn) % cycle;
                var clock = t < _journeySeconds + EndPause
                    ? Mathf.Min(t, _journeySeconds)
                    : _journeySeconds - Mathf.Min(t - _journeySeconds - EndPause, _journeySeconds);
                foreach (var leg in _journey)
                {
                    if (clock > leg.Seconds && leg != _journey[^1]) { clock -= leg.Seconds; continue; }
                    var share = Mathf.Clamp01(clock / leg.Seconds) * leg.Length;
                    var i = 1;
                    while (i < leg.Points.Length - 1 && leg.Along[i] < share) i++;
                    var span = leg.Along[i] - leg.Along[i - 1];
                    var world = Vector3.Lerp(leg.Points[i - 1], leg.Points[i], span > 1e-4f ? (share - leg.Along[i - 1]) / span : 0f);
                    var m = leg.Ride ? _rider : _walker;
                    m.Has = true;
                    m.World = world;
                    if (leg.Ride) m.Body.style.backgroundColor = leg.Colour;
                    break;
                }
            }

            foreach (var m in new[] { _walker, _rider })
            {
                if (!m.Has) { m.Root.style.display = DisplayStyle.None; continue; }
                if (Place(camera, m, Vector2.zero, out var at)) Claim(new Rect(at.x - 17, at.y - 17, 34, 34));
            }
        }

        public void SetEnd(bool origin, Vector3? world)
        {
            var m = origin ? _origin : _destination;
            var had = m.Has;
            m.Has = world.HasValue;
            if (world.HasValue)
            {
                if (!had || (m.World - world.Value).sqrMagnitude > 1f) m.Born = Time.unscaledTime;   // appear again on a new point
                m.World = world.Value;
            }
        }

        public void SetTraveller(Vector3? world)
        {
            _me.Has = world.HasValue;
            if (world.HasValue) _me.World = world.Value;
        }

        public void SetStopWorld(string id, Vector3 world)
        {
            if (_stops.TryGetValue(id, out var m)) { m.World = world; m.Has = true; }
        }

        public void Clear()
        {
            SetEnd(true, null);
            SetEnd(false, null);
            SetTraveller(null);
            RouteStops.Clear();
            RouteBuses.Clear();
            SetRouteIcons(Array.Empty<(RouteIcon, Vector3, string, Color)>());
            SetJourney(Array.Empty<(Vector3[], bool, Color)>());
        }

        public void SetVisible(bool visible) => Root.style.display = visible ? DisplayStyle.Flex : DisplayStyle.None;

        // ------------------------------------------------------------------ frame

        /// <summary>Moves every marker to its projected point; `buses` are the shown shuttles this frame.</summary>
        public void Update(Camera camera, IEnumerable<(string Id, Vector3 World, float Heading, VehicleState State)> buses,
            Func<string, (string Label, Color Colour)> busStyle)
        {
            if (camera == null || Root.panel == null || Root.resolvedStyle.display == DisplayStyle.None) return;
            _taken.Clear();
            var now = Time.unscaledTime;
            // Pins first: they claim their space, later labels avoid them.
            PlacePin(camera, _origin, now);
            PlacePin(camera, _destination, now);
            PlaceRouteIcons(camera);
            PlaceJourney(camera);
            if (Place(camera, _me, Vector2.zero, out _))
            {
                var pulse = (now * .8f) % 1f;
                _me.Pulse.style.scale = new Scale(Vector2.one * (1f + pulse * 1.4f));
                _me.Pulse.style.opacity = 1f - pulse;
            }

            var seen = new HashSet<string>();
            foreach (var (id, world, heading, state) in buses)
            {
                seen.Add(id);
                if (!_buses.TryGetValue(id, out var m)) _buses[id] = m = BusMarker(id);
                m.World = world + Vector3.up * 5f;
                m.Has = ShowBuses;
                var (label, colour) = busStyle(id);
                if (m.Title.text != label) m.Title.text = label;
                m.Label.style.backgroundColor = colour;
                m.Dot.style.backgroundColor = state.Moving ? new Color(.25f, .78f, .47f) : state.State == "정차" || state.State == "회차 대기" ? new Color(1f, .74f, .27f) : new Color(.6f, .65f, .7f);
                m.Root.style.opacity = RouteBuses.Count == 0 || RouteBuses.Contains(id) ? 1f : .55f;
                if (Place(camera, m, Vector2.zero, out var at))
                {
                    // Heading arrow: the bus's forward direction projected on the screen (▲ points up at 0°).
                    var ahead = world + ShipCoordinates.HeadingToUnity(heading) * Vector3.right * 10f;
                    var tip = RuntimePanelUtils.CameraTransformWorldToPanel(Root.panel, ahead, camera);
                    var dir = tip - RuntimePanelUtils.CameraTransformWorldToPanel(Root.panel, world, camera);
                    m.Arrow.style.rotate = new Rotate(Mathf.Atan2(dir.x, -dir.y) * Mathf.Rad2Deg);
                    Claim(new Rect(at.x - 13, at.y - 13, 26 + m.Title.text.Length * 7 + 20, 26));
                }
            }

            foreach (var pair in _buses)
                if (!seen.Contains(pair.Key)) pair.Value.Root.style.display = DisplayStyle.None;

            var distance = camera.transform.position.y;   // height above the yard decides the stop detail level
            foreach (var pair in _stops)
            {
                var m = pair.Value;
                var onRoute = RouteStops.Contains(pair.Key);
                var visible = ShowStops && m.Has;
                if (!visible) { m.Root.style.display = DisplayStyle.None; continue; }
                if (!Place(camera, m, Vector2.zero, out var at)) continue;
                m.Body.style.backgroundColor = SignBlue;
                var edge = onRoute ? SignOnRoute : Color.white;
                m.Body.style.borderTopColor = m.Body.style.borderBottomColor = m.Body.style.borderLeftColor = m.Body.style.borderRightColor = edge;
                m.Body.style.scale = new Scale(Vector2.one * (onRoute ? 1.15f : 1f));
                // Names close in, route badges closer; stops of the chosen route always say their name.
                var showName = onRoute || distance < 700f;
                var showRoutes = onRoute || distance < 420f;
                for (var i = 2; i < m.Label.childCount; i++) m.Label[i].style.display = showRoutes ? DisplayStyle.Flex : DisplayStyle.None;
                var labelRect = new Rect(at.x + 16, at.y - 40, m.Title.text.Length * 11 + (showRoutes ? 26 * (m.Label.childCount - 2) : 0) + 14, 22);
                var free = showName && !Overlaps(labelRect);
                m.Label.style.display = free ? DisplayStyle.Flex : DisplayStyle.None;
                if (free) Claim(labelRect);
                Claim(new Rect(at.x - 14, at.y - 43, 28, 46));
            }
        }

        private void PlacePin(Camera camera, Marker m, float now)
        {
            if (!Place(camera, m, Vector2.zero, out var at)) return;
            // Appear: grow with an overshoot (the destination bounces twice), then rest; the origin keeps a soft pulse.
            var t = Mathf.Clamp01((now - m.Born) / (m.Bounce ? .7f : .45f));
            var scale = m.Bounce ? 1f - Mathf.Exp(-6f * t) * Mathf.Cos(t * 14f) : 1f + 2.2f * Mathf.Pow(t - 1f, 3f) + 1.2f * Mathf.Pow(t - 1f, 2f);
            var lift = m.Bounce ? Mathf.Abs(Mathf.Sin(t * Mathf.PI * 2f)) * (1f - t) * 14f : 0f;
            m.Body.style.scale = new Scale(Vector2.one * Mathf.Max(0f, scale));
            m.Body.style.translate = new Translate(0, -lift);
            if (m.Pulse != null)
            {
                var p = (now * .6f) % 1f;
                m.Pulse.style.scale = new Scale(Vector2.one * (.6f + p * 1.6f));
                m.Pulse.style.opacity = .7f * (1f - p);
            }

            Claim(new Rect(at.x - 26, at.y - 50, 52, 54));
        }

        /// <summary>Projects the marker's world point; hides it behind the camera or off screen.</summary>
        private bool Place(Camera camera, Marker m, Vector2 offset, out Vector2 at)
        {
            at = default;
            var viewport = camera.WorldToViewportPoint(m.World);
            var inside = m.Has && viewport.z > 0f && viewport.x > -.05f && viewport.x < 1.05f && viewport.y > -.05f && viewport.y < 1.05f;
            m.Root.style.display = inside ? DisplayStyle.Flex : DisplayStyle.None;
            if (!inside) return false;
            at = RuntimePanelUtils.CameraTransformWorldToPanel(Root.panel, m.World, camera) + offset;
            m.Root.style.translate = new Translate(at.x, at.y);
            return true;
        }

        private bool Overlaps(Rect r)
        {
            foreach (var t in _taken) if (t.Overlaps(r)) return true;
            return false;
        }

        private void Claim(Rect r) => _taken.Add(r);
    }
}
