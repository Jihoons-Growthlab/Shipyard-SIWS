using System;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using NUnit.Framework;
using UnityEngine;

namespace ShipyardTwin.Tests
{
    /// <summary>The twin's shuttle simulation reproduces the ERP vectors (apps/erp/shuttle_sim_vectors.py), like the portal.</summary>
    public sealed class ShuttleSimulationTests
    {
        [Serializable]
        private sealed class Fixture
        {
            public ShuttleNetworkDoc network;
            public ShuttleTripRow[] trips;
            public Sample[] samples;
        }

        [Serializable]
        private sealed class Sample
        {
            public double t;
            public Expected[] states;
        }

        [Serializable]
        private sealed class Expected
        {
            public string vehicle, state, route, trip, next_stop, stop;
            public double x, y, heading, speed, next_arrival;
        }

        private const double Missing = -99999;

        private static Fixture Load()
        {
            var path = Path.GetFullPath(Path.Combine(Application.dataPath, "../../../../shared/contracts/fixtures/shuttle_sim_vectors.json"));
            Assert.IsTrue(File.Exists(path), path);
            // JsonUtility cannot read null numbers: mark them so the comparison can skip them.
            var json = Regex.Replace(File.ReadAllText(path), "\"(x|y|heading|next_arrival|next_departure)\": null", "\"$1\": " + Missing);
            return JsonUtility.FromJson<Fixture>(json);
        }

        [Test]
        public void Port_MatchesTheErpVectors()
        {
            var fixture = Load();
            var fleet = new ShuttleSimulation(fixture.network, fixture.trips);
            var checks = 0;
            foreach (var sample in fixture.samples)
            {
                foreach (var e in sample.states)
                {
                    var got = fleet.State(e.vehicle, sample.t);
                    var at = $"t={sample.t} {e.vehicle}";
                    Assert.AreEqual(e.state, got.State, at + " state");
                    // JsonUtility reads a JSON null string as "": compare both as "no value".
                    Assert.AreEqual(e.trip ?? string.Empty, got.Trip ?? string.Empty, at + " trip");
                    Assert.AreEqual(e.next_stop ?? string.Empty, got.NextStop ?? string.Empty, at + " next stop");
                    if (e.x != Missing)
                    {
                        Assert.AreEqual(e.x, got.X, 1e-3, at + " x");
                        Assert.AreEqual(e.y, got.Y, 1e-3, at + " y");
                        Assert.AreEqual(e.heading, got.Heading, 1e-3, at + " heading");
                    }
                    else Assert.IsFalse(got.HasPosition, at + " position");

                    Assert.AreEqual(e.speed, got.Speed, 1e-2, at + " speed");
                    if (e.next_arrival != Missing) Assert.AreEqual(e.next_arrival, got.NextArrival, 1e-3, at + " next arrival");
                    checks++;
                }
            }

            Assert.Greater(checks, 30);
        }

        [Test]
        public void Navigation_FollowsLegsAndRidesWithTheBus()
        {
            var fixture = Load();
            var fleet = new ShuttleSimulation(fixture.network, fixture.trips);
            var trip = fixture.trips.First(t => t.vehicle == "V1" && !t.back);
            var ride = new RouteLegRow
            {
                kind = "ride", trip = trip.id, vehicle = new RouteVehicle { id = "V1", name = "1호" }, t0 = trip.stops[0].dep,
                t1 = trip.stops[2].arr, distance_m = 1000, path_xy = new[] { 0f, 0f, 600f, 0f, 600f, 400f },
                stop_times = trip.stops.Select(s => new RouteStopTime { stop = s.stop, name = s.stop, arr = s.arr, dep = s.dep }).ToArray(),
                board = new RoutePoint { name = "정문" }, alight = new RoutePoint { name = "안벽" },
            };
            var option = new RouteOptionRow
            {
                t0 = trip.stops[0].dep - 3, t1 = ride.t1 + 2, distance_m = 1000 + 70 + 70,
                legs = new[]
                {
                    new RouteLegRow { kind = "walk", t0 = trip.stops[0].dep - 3, t1 = trip.stops[0].dep - 2, distance_m = 70, path_xy = new[] { -70f, 0f, 0f, 0f } },
                    new RouteLegRow { kind = "wait", t0 = trip.stops[0].dep - 2, t1 = trip.stops[0].dep, path_xy = new float[0] },
                    ride,
                    new RouteLegRow { kind = "walk", t0 = ride.t1, t1 = ride.t1 + 2, distance_m = 70, path_xy = new[] { 600f, 400f, 600f, 470f } },
                },
            };
            Assert.AreEqual("ready", NavigationState.At(option, option.t0 - 1, fleet).Phase);
            Assert.AreEqual("walking", NavigationState.At(option, option.t0 + .5, fleet).Phase);
            Assert.AreEqual("waiting", NavigationState.At(option, trip.stops[0].dep - 1, fleet).Phase);
            var riding = NavigationState.At(option, trip.stops[0].dep + 2, fleet);
            Assert.AreEqual("riding", riding.Phase);
            var bus = fleet.State("V1", trip.stops[0].dep + 2);
            Assert.AreEqual(bus.X, riding.X, 1e-6, "the rider is where the bus is");
            Assert.AreEqual(bus.Y, riding.Y, 1e-6);
            Assert.AreEqual("alighting", NavigationState.At(option, ride.t1 + .1, fleet).Phase);
            var arrived = NavigationState.At(option, option.t1 + 1, fleet);
            Assert.AreEqual("arrived", arrived.Phase);
            Assert.AreEqual(0, arrived.RemainingMetres);
        }

        [Test]
        public void Clock_SeeksPausesAndScales()
        {
            var clock = new SimulationClock();
            clock.Seek(8 * 60);
            Assert.IsFalse(clock.Live);
            clock.SetRate(60);
            clock.Tick(1f);
            Assert.AreEqual(8 * 60 + 1, clock.Minutes, 1e-6);
            clock.Pause();
            clock.Tick(10f);
            Assert.AreEqual(8 * 60 + 1, clock.Minutes, 1e-6);
            Assert.AreEqual("08:01:00", SimulationClock.Text(clock.Minutes, true));
            Assert.AreEqual("남", NavigationState.Compass(235, 55));
        }
    }
}
