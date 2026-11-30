using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using UnityEngine;

namespace ShipyardTwin
{
    // Yard shuttle operation and navigation in the twin, on one simulation clock (docs/spatial-routing.md):
    // ShuttleSimulation ports apps/erp/shuttle_sim.py (Fleet.state) over the ERP's trips and is checked against
    // shared/contracts/fixtures/shuttle_sim_vectors.json like the portal port (nav/fleet.js); NavigationState follows
    // one ERP route option (walk, wait, ride in the very bus of its trip, walk). Pure, deterministic, no Unity objects.

    [Serializable]
    public sealed class TripStop
    {
        public string stop;
        public double arr, dep;
    }

    [Serializable]
    public sealed class ShuttleTripRow
    {
        public string id, route, vehicle, basis;
        public bool back;
        public TripStop[] stops = new TripStop[0];
    }

    [Serializable]
    public sealed class ShuttleServiceRow
    {
        public string route, basis;
        public string[] vehicles = new string[0];
        public float published_headway_min, effective_headway_min;
        public int trips;
    }

    [Serializable]
    public sealed class ShuttleScheduleDoc
    {
        public ShuttleServiceRow[] routes = new ShuttleServiceRow[0];
        public ShuttleTripRow[] trips = new ShuttleTripRow[0];
        public string[] assumptions = new string[0];
    }

    [Serializable]
    public sealed class ShuttleVehicleRow
    {
        public string id, name, route, vehicle_type, plate_no, service_status;
    }

    [Serializable]
    public sealed class ShuttlePlanRow
    {
        public string vehicle, route, start_stop, first_departure, last_departure, data_basis;
    }

    public struct VehicleState
    {
        public string Vehicle, Route, Trip, State, Stop, NextStop;
        public bool HasPosition;
        public double X, Y, Heading, Speed, NextArrival;

        public bool Moving => State == "출발" || State == "운행 중" || State == "정류장 접근";
    }

    /// <summary>Common simulation time of the twin's yard traffic: minutes after local midnight (Asia/Seoul).</summary>
    public sealed class SimulationClock
    {
        public const double Day = 1440;
        public double Minutes { get; private set; } = LiveMinutes();
        public double Rate { get; private set; } = 1;
        public bool Playing { get; private set; } = true;
        public bool Live { get; private set; } = true;
        public event Action Changed;

        public static double LiveMinutes() => DateTime.UtcNow.AddHours(9).TimeOfDay.TotalMinutes;

        public void Tick(float seconds)
        {
            if (!Playing) return;
            Minutes = Live ? LiveMinutes() : Math.Min(Day - 1e-6, Minutes + seconds * Rate / 60.0);
        }

        public void Play() { Playing = true; Changed?.Invoke(); }
        public void Pause() { Live = false; Playing = false; Changed?.Invoke(); }
        public void Toggle() { if (Playing) Pause(); else Play(); }
        public void SetRate(double rate) { Rate = rate; if (Math.Abs(rate - 1) > 1e-9) Live = false; Changed?.Invoke(); }
        public void Seek(double minutes) { Live = false; Minutes = Math.Max(0, Math.Min(Day - 1e-6, minutes)); Changed?.Invoke(); }
        public void GoLive() { Live = true; Rate = 1; Playing = true; Minutes = LiveMinutes(); Changed?.Invoke(); }

        public static string Text(double minutes, bool seconds = false)
        {
            var total = (int)Math.Round((((minutes % Day) + Day) % Day) * (seconds ? 60 : 1));
            var m = seconds ? total / 60 : total;
            var text = (m / 60 % 24).ToString("00") + ":" + (m % 60).ToString("00");
            return seconds ? text + ":" + (total % 60).ToString("00") : text;
        }
    }

    public sealed class ShuttleSimulation
    {
        public const double AccelShare = 0.15, ApproachShare = 0.85;

        private readonly Dictionary<string, ShuttleRouteRow> _routes = new Dictionary<string, ShuttleRouteRow>();
        private readonly Dictionary<string, Vector2> _stops = new Dictionary<string, Vector2>();
        private readonly Dictionary<string, ShuttleVehicleRow> _vehicles = new Dictionary<string, ShuttleVehicleRow>();
        private readonly Dictionary<string, List<ShuttleTripRow>> _byVehicle = new Dictionary<string, List<ShuttleTripRow>>();
        private readonly Dictionary<string, List<double[]>> _legs = new Dictionary<string, List<double[]>>();

        public ShuttleSimulation(ShuttleNetworkDoc network, IEnumerable<ShuttleTripRow> trips)
        {
            foreach (var route in network.routes.Where(r => r.legs.Length > 0)) _routes[route.id] = route;
            foreach (var stop in network.stops) _stops[stop.id] = new Vector2(stop.x, stop.y);
            foreach (var vehicle in network.vehicles ?? new ShuttleVehicleRow[0]) _vehicles[vehicle.id] = vehicle;
            foreach (var trip in trips ?? Enumerable.Empty<ShuttleTripRow>())
            {
                if (string.IsNullOrEmpty(trip.vehicle)) continue;
                if (!_byVehicle.TryGetValue(trip.vehicle, out var list)) _byVehicle[trip.vehicle] = list = new List<ShuttleTripRow>();
                list.Add(trip);
            }
        }

        public IEnumerable<string> Vehicles => _vehicles.Keys.OrderBy(k => k, StringComparer.Ordinal);
        public ShuttleVehicleRow Vehicle(string id) => _vehicles.TryGetValue(id, out var v) ? v : null;
        public ShuttleRouteRow Route(string id) => id != null && _routes.TryGetValue(id, out var r) ? r : null;

        public static double Travelled(double u, double a = AccelShare)
        {
            u = Math.Max(0, Math.Min(1, u));
            var top = 1 / (1 - a);
            if (u < a) return top * u * u / (2 * a);
            if (u > 1 - a) return 1 - top * (1 - u) * (1 - u) / (2 * a);
            return top * (a / 2 + u - a);
        }

        public static double SpeedShare(double u, double a = AccelShare)
        {
            u = Math.Max(0, Math.Min(1, u));
            var top = 1 / (1 - a);
            return top * (u < a ? u / a : u > 1 - a ? (1 - u) / a : 1);
        }

        /// <summary>Point and heading (deg) at a share of a flat x,y polyline (shuttle_sim.along).</summary>
        public static (double X, double Y, double Heading) Along(double[] xy, double share)
        {
            var n = xy.Length / 2;
            var lengths = new double[Math.Max(0, n - 1)];
            var total = 0.0;
            for (var i = 0; i + 1 < n; i++)
            {
                lengths[i] = Math.Sqrt(Sq(xy[2 * i + 2] - xy[2 * i]) + Sq(xy[2 * i + 3] - xy[2 * i + 1]));
                total += lengths[i];
            }

            var left = total * Math.Max(0, Math.Min(1, share));
            for (var i = 0; i < lengths.Length; i++)
            {
                if (left <= lengths[i] || i == lengths.Length - 1)
                {
                    var k = lengths[i] > 0 ? Math.Min(1, left / lengths[i]) : 0;
                    double ax = xy[2 * i], ay = xy[2 * i + 1], bx = xy[2 * i + 2], by = xy[2 * i + 3];
                    var heading = Math.Atan2(by - ay, bx - ax) * 180 / Math.PI;
                    return (ax + (bx - ax) * k, ay + (by - ay) * k, ((heading % 360) + 360) % 360);
                }

                left -= lengths[i];
            }

            return (n > 0 ? xy[0] : 0, n > 0 ? xy[1] : 0, 0);
        }

        private static double Sq(double v) => v * v;

        /// <summary>Paths of a trip's legs in travel order (reversed for the return direction).</summary>
        private List<double[]> Legs(ShuttleTripRow trip)
        {
            var key = trip.route + (trip.back ? "R" : "F");
            if (_legs.TryGetValue(key, out var legs)) return legs;
            var route = _routes[trip.route];
            legs = route.legs.Select(l => l.path_xy.Select(v => (double)v).ToArray()).ToList();
            if (trip.back)
            {
                legs.Reverse();
                legs = legs.Select(Reverse).ToList();
            }

            return _legs[key] = legs;
        }

        private static double[] Reverse(double[] xy)
        {
            var n = xy.Length / 2;
            var r = new double[xy.Length];
            for (var i = 0; i < n; i++)
            {
                r[2 * i] = xy[2 * (n - 1 - i)];
                r[2 * i + 1] = xy[2 * (n - 1 - i) + 1];
            }

            return r;
        }

        private double HeadingAtStop(ShuttleTripRow trip, int index)
        {
            var legs = Legs(trip);
            if (index < legs.Count) return Along(legs[index], 0).Heading;
            var last = legs[legs.Count - 1];
            return Along(last.Skip(last.Length - 4).ToArray(), 1).Heading;
        }

        public VehicleState State(string id, double now)
        {
            var vehicle = _vehicles[id];
            var s = new VehicleState { Vehicle = id, Route = vehicle.route };
            if (vehicle.service_status == "정비") { s.State = "정비"; return s; }
            if (!_byVehicle.TryGetValue(id, out var trips)) { s.State = vehicle.service_status == "대기" ? "대기" : "미배정"; return s; }
            var i = -1;
            while (i + 1 < trips.Count && trips[i + 1].stops[0].dep <= now) i++;
            void At(string stop) { var p = _stops[stop]; s.X = p.x; s.Y = p.y; s.HasPosition = true; s.Stop = stop; }
            if (i < 0)
            {
                var first = trips[0];
                At(first.stops[0].stop);
                s.State = "운행 전"; s.Route = first.route; s.Trip = first.id; s.Heading = HeadingAtStop(first, 0); s.NextStop = first.stops[1].stop;
                return s;
            }

            var trip = trips[i];
            var stops = trip.stops;
            s.Route = trip.route;
            s.Trip = trip.id;
            if (now >= stops[stops.Length - 1].arr)
            {
                var following = i + 1 < trips.Count ? trips[i + 1] : null;
                At(stops[stops.Length - 1].stop);
                s.State = following != null ? "회차 대기" : "운행 종료";
                s.Heading = HeadingAtStop(trip, stops.Length - 1);
                s.NextStop = following?.stops[1].stop;
                return s;
            }

            var legs = Legs(trip);
            for (var k = 0; k < stops.Length - 1; k++)
            {
                TripStop here = stops[k], there = stops[k + 1];
                if (now < here.dep)
                {
                    At(here.stop);
                    s.State = "정차"; s.Heading = HeadingAtStop(trip, k); s.NextStop = there.stop; s.NextArrival = there.arr;
                    return s;
                }

                if (now < there.arr)
                {
                    var u = (now - here.dep) / (there.arr - here.dep);
                    var p = Along(legs[k], Travelled(u));
                    var route = _routes[trip.route];
                    var legIndex = trip.back ? route.legs.Length - 1 - k : k;
                    s.X = p.X; s.Y = p.Y; s.Heading = p.Heading; s.HasPosition = true;
                    s.Speed = Math.Round(SpeedShare(u) * route.legs[legIndex].length_m / Math.Max(1e-6, there.arr - here.dep) * 60 / 1000 * 100) / 100;
                    s.State = u < AccelShare ? "출발" : u > ApproachShare ? "정류장 접근" : "운행 중";
                    s.NextStop = there.stop;
                    s.NextArrival = there.arr;
                    return s;
                }
            }

            At(stops[stops.Length - 1].stop);
            s.State = "운행 종료";
            return s;
        }
    }

    /// <summary>Where a traveller following one ERP route option is at a time (portal nav/navigation.js).</summary>
    public struct NavigationPoint
    {
        public string Phase;        // ready, walking, waiting, riding, alighting, driving, arrived
        public int Leg;
        public double X, Y, Heading, RemainingMetres, RemainingMinutes, Eta, LegRemainingMetres;
        public string NextStop;
        public double NextStopArrival;
        public VehicleState Bus;
    }

    public static class NavigationState
    {
        public static readonly Dictionary<string, string> Labels = new Dictionary<string, string>
        {
            { "ready", "출발 전" }, { "walking", "도보 이동" }, { "waiting", "셔틀 대기" }, { "riding", "셔틀 탑승" },
            { "alighting", "하차" }, { "driving", "차량 이동" }, { "arrived", "도착" },
        };

        private const double AlightMinutes = 0.4;

        private static double Length(Vector2[] path)
        {
            var total = 0.0;
            for (var i = 1; i < path.Length; i++) total += Vector2.Distance(path[i - 1], path[i]);
            return total;
        }

        public static NavigationPoint At(RouteOptionRow option, double t, ShuttleSimulation fleet)
        {
            var legs = option.legs;
            var total = legs.Where(l => l.kind != "wait").Sum(l => (double)l.distance_m);
            var result = new NavigationPoint { Eta = option.t1, RemainingMinutes = Math.Max(0, option.t1 - t) };
            if (t >= option.t1 || t < option.t0)
            {
                var arrived = t >= option.t1;
                var leg = arrived ? legs.Last(l => l.path_xy.Length >= 4) : legs.First(l => l.path_xy.Length >= 4);
                var path = leg.Points();
                var end = arrived ? path[path.Length - 1] : path[0];
                var before = arrived ? path[path.Length - 2] : path[1];
                result.Phase = arrived ? "arrived" : "ready";
                result.X = end.x; result.Y = end.y;
                result.Heading = arrived ? Mathf.Atan2(end.y - before.y, end.x - before.x) * Mathf.Rad2Deg : Mathf.Atan2(before.y - end.y, before.x - end.x) * Mathf.Rad2Deg;
                result.RemainingMetres = arrived ? 0 : total;
                result.Leg = arrived ? legs.Length - 1 : 0;
                return result;
            }

            var index = Math.Max(0, Array.FindIndex(legs, l => t >= l.t0 && t < l.t1));
            var current = legs[index];
            var done = legs.Take(index).Where(l => l.kind != "wait").Sum(l => (double)l.distance_m);
            var u = (t - current.t0) / Math.Max(1e-6, current.t1 - current.t0);
            result.Leg = index;
            if (current.kind == "wait")
            {
                var ride = legs[Math.Min(index + 1, legs.Length - 1)];
                var p = ride.Points()[0];
                result.Phase = "waiting";
                result.X = p.x; result.Y = p.y;
                if (fleet != null && ride.vehicle != null && !string.IsNullOrEmpty(ride.vehicle.id) && fleet.Vehicle(ride.vehicle.id) != null)
                    result.Bus = fleet.State(ride.vehicle.id, t);
            }
            else if (current.kind == "ride")
            {
                var bus = fleet != null && current.vehicle != null && !string.IsNullOrEmpty(current.vehicle.id) && fleet.Vehicle(current.vehicle.id) != null
                    ? fleet.State(current.vehicle.id, t) : default;
                if (bus.HasPosition && bus.Trip == current.trip)
                {
                    result.X = bus.X; result.Y = bus.Y; result.Heading = bus.Heading;
                }
                else
                {
                    var p = ShuttleSimulation.Along(current.path_xy.Select(v => (double)v).ToArray(), ShuttleSimulation.Travelled(u));
                    result.X = p.X; result.Y = p.Y; result.Heading = p.Heading;
                }

                result.Bus = bus;
                result.Phase = "riding";
                var next = current.stop_times.FirstOrDefault(s => s.arr > t + 1e-6);
                result.NextStop = next?.name;
                result.NextStopArrival = next?.arr ?? current.t1;
                done += current.distance_m * Math.Min(1, Math.Max(0, u));
            }
            else
            {
                var path = current.Points();
                var length = Length(path);
                var p = ShuttleSimulation.Along(current.path_xy.Select(v => (double)v).ToArray(), u);
                result.X = p.X; result.Y = p.Y; result.Heading = p.Heading;
                result.LegRemainingMetres = length * (1 - u);
                var afterRide = index > 0 && legs[index - 1].kind == "ride";
                result.Phase = current.kind == "drive" ? "driving" : afterRide && t - current.t0 < AlightMinutes ? "alighting" : "walking";
                done += current.distance_m * u;
            }

            result.RemainingMetres = Math.Max(0, total - done);
            return result;
        }

        public static string Compass(double heading, double xAxisBearing)
        {
            var words = new[] { "북", "북동", "동", "남동", "남", "남서", "서", "북서" };
            var bearing = (((xAxisBearing - heading) % 360) + 360) % 360;
            return words[(int)Math.Round(bearing / 45) % 8];
        }

        public static string Km(double metres) =>
            metres >= 1000 ? (metres / 1000).ToString("0.0", CultureInfo.InvariantCulture) + " km" : Math.Round(metres) + " m";

        public static string Minutes(double minutes) => minutes < 1 ? Math.Max(0, Math.Round(minutes * 60)) + "초" : Math.Round(minutes) + "분";
    }
}
