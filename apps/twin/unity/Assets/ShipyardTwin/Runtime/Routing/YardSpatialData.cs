using System;
using System.Collections.Generic;
using System.Globalization;
using System.Threading;
using System.Threading.Tasks;
using GrowthLab.Network;
using UnityEngine;

namespace ShipyardTwin
{
    // ERP shared spatial data and route finder (docs/spatial-routing.md). Field names follow the ERP JSON; nested
    // coordinate arrays are read from their flat *_xy twins because JsonUtility cannot read arrays of arrays.

    [Serializable]
    public sealed class SpatialNetworkDoc
    {
        public int version;
        public float walk_m_per_min;
        public SpatialCoordinates coordinates = new SpatialCoordinates();
        public SpatialNode[] nodes = new SpatialNode[0];
        public SpatialLink[] links = new SpatialLink[0];
        public SpatialAccess[] access = new SpatialAccess[0];
        public SpatialPlace[] places = new SpatialPlace[0];
    }

    /// <summary>Coordinate frame of the ERP spatial data: yard metres with the site's geo reference.</summary>
    [Serializable]
    public sealed class SpatialCoordinates
    {
        public string frame, unit;
        public YardSite site;
    }

    [Serializable]
    public sealed class SpatialNode
    {
        public string id, name, node_kind;
        public float x, y;
    }

    [Serializable]
    public sealed class SpatialLink
    {
        public string id, from_node, to_node, name, access, direction, link_kind, data_source;
        public float width_m, length_m;
        public int speed_kmh;
        public float[] path_xy = new float[0];

        public Vector2[] Points() => YardSpatial.Points(path_xy);

        /// <summary>Roads the twin scenery does not draw yet (supplemented or surveyed in the ERP).</summary>
        public bool NotInScenery => data_source != "트윈 도로";
    }

    [Serializable]
    public sealed class SpatialAccess
    {
        public string id, target_type, target, node;
        public float x, y, length_m;
    }

    [Serializable]
    public sealed class SpatialPlace
    {
        public string @ref, kind, id, name, category;
        public float x, y;
        public bool routable;

        public string Label => kind == "정류장" ? name + " 정류장" : name;
    }

    [Serializable]
    public sealed class ShuttleNetworkDoc
    {
        public string timezone;
        public ShuttleStopRow[] stops = new ShuttleStopRow[0];
        public ShuttleRouteRow[] routes = new ShuttleRouteRow[0];
        public ShuttleVehicleRow[] vehicles = new ShuttleVehicleRow[0];
        public ShuttlePlanRow[] plans = new ShuttlePlanRow[0];
    }

    [Serializable]
    public sealed class ShuttleStopRow
    {
        public string id, name, location;
        public float x, y;
    }

    [Serializable]
    public sealed class ShuttleRouteRow
    {
        public string id, name, color, first_departure, last_departure;
        public int headway_min, run_min;
        public string[] stops = new string[0];
        public ShuttleLegRow[] legs = new ShuttleLegRow[0];

        public Color Colour => YardSpatial.ParseColor(color, new Color(0.08f, 0.41f, 0.65f));
    }

    [Serializable]
    public sealed class ShuttleLegRow
    {
        public string @from, to, path_source;
        public int run_min;
        public float length_m;
        public float[] path_xy = new float[0];
    }

    [Serializable]
    public sealed class RoutePoint
    {
        public string @ref, name;
        public float x, y;
    }

    [Serializable]
    public sealed class RouteVehicle
    {
        public string id, name;
    }

    [Serializable]
    public sealed class RouteStopTime
    {
        public string stop, name;
        public double arr, dep;
    }

    [Serializable]
    public sealed class RouteLegRow
    {
        public string kind, start, end, route, route_name, color, headsign, trip, basis;
        public RoutePoint @from, to, at, board, alight;
        public RouteVehicle vehicle;
        public float distance_m, minutes;
        public double t0, t1;
        public int stop_count;
        public string[] stops = new string[0];
        public RouteStopTime[] stop_times = new RouteStopTime[0];
        public float[] path_xy = new float[0];

        public Vector2[] Points() => YardSpatial.Points(path_xy);
    }

    [Serializable]
    public sealed class RouteOptionRow
    {
        public string mode, label, depart, arrive;
        public bool fastest;
        public float total_min, distance_m, walk_m, walk_min, wait_min, ride_min;
        public double t0, t1;
        public int transfers;
        public RouteLegRow[] legs = new RouteLegRow[0];
        public float[] path_xy = new float[0];
    }

    [Serializable]
    public sealed class RouteResult
    {
        public RoutePoint @from, to;
        public string at, mode;
        public RouteOptionRow[] options = new RouteOptionRow[0];
        public string[] notes = new string[0];
    }

    [Serializable]
    public sealed class SpatialSnapshot
    {
        public const string Format = "siws-spatial/1";
        public string format, exported_at;
        public SpatialNetworkDoc spatial_network;
        public ShuttleNetworkDoc shuttle_network;
        public ShuttleScheduleDoc shuttle_schedule;
    }

    public static class YardSpatial
    {
        /// <summary>Resources path of the offline copy (pipeline/export_spatial.py).</summary>
        public const string SnapshotResource = "ShipyardTwin/spatial.snapshot";

        public static Vector2[] Points(float[] xy)
        {
            if (xy == null) return new Vector2[0];
            var points = new Vector2[xy.Length / 2];
            for (var i = 0; i < points.Length; i++) points[i] = new Vector2(xy[2 * i], xy[2 * i + 1]);
            return points;
        }

        public static Color ParseColor(string hex, Color fallback) =>
            !string.IsNullOrEmpty(hex) && ColorUtility.TryParseHtmlString(hex, out var c) ? c : fallback;

        public static SpatialNetworkDoc ParseSpatial(string json) => Normalise(JsonUtility.FromJson<SpatialNetworkDoc>(json));

        public static ShuttleNetworkDoc ParseShuttle(string json)
        {
            var doc = JsonUtility.FromJson<ShuttleNetworkDoc>(json) ?? new ShuttleNetworkDoc();
            doc.stops ??= new ShuttleStopRow[0];
            doc.routes ??= new ShuttleRouteRow[0];
            doc.vehicles ??= new ShuttleVehicleRow[0];
            doc.plans ??= new ShuttlePlanRow[0];
            foreach (var route in doc.routes)
            {
                route.stops ??= new string[0];
                route.legs ??= new ShuttleLegRow[0];
            }

            return doc;
        }

        public static RouteResult ParseRoute(string json)
        {
            var result = JsonUtility.FromJson<RouteResult>(json) ?? new RouteResult();
            result.options ??= new RouteOptionRow[0];
            result.notes ??= new string[0];
            foreach (var option in result.options)
            {
                option.legs ??= new RouteLegRow[0];
                foreach (var leg in option.legs) leg.stop_times ??= new RouteStopTime[0];
            }
            return result;
        }

        public static SpatialSnapshot ParseSnapshot(string json)
        {
            var snapshot = JsonUtility.FromJson<SpatialSnapshot>(json);
            if (snapshot == null || snapshot.format != SpatialSnapshot.Format)
                throw new FormatException("Not a " + SpatialSnapshot.Format + " file (run pipeline/export_spatial.py).");
            snapshot.spatial_network = Normalise(snapshot.spatial_network);
            snapshot.shuttle_network = ParseShuttle(JsonUtility.ToJson(snapshot.shuttle_network ?? new ShuttleNetworkDoc()));
            snapshot.shuttle_schedule = ParseSchedule(snapshot.shuttle_schedule);
            return snapshot;
        }

        public static ShuttleScheduleDoc ParseSchedule(ShuttleScheduleDoc doc)
        {
            doc ??= new ShuttleScheduleDoc();
            doc.trips ??= new ShuttleTripRow[0];
            doc.routes ??= new ShuttleServiceRow[0];
            doc.assumptions ??= new string[0];
            foreach (var trip in doc.trips) trip.stops ??= new TripStop[0];
            return doc;
        }

        private static SpatialNetworkDoc Normalise(SpatialNetworkDoc doc)
        {
            doc ??= new SpatialNetworkDoc();
            doc.nodes ??= new SpatialNode[0];
            doc.links ??= new SpatialLink[0];
            doc.access ??= new SpatialAccess[0];
            doc.places ??= new SpatialPlace[0];
            return doc;
        }

        /// <summary>Places whose name, ID or category contain the query (stops first), for the route finder fields.</summary>
        public static List<SpatialPlace> Search(IEnumerable<SpatialPlace> places, string query, int limit = 8)
        {
            var found = new List<SpatialPlace>();
            var q = (query ?? string.Empty).Trim();
            if (q.Length == 0) return found;
            foreach (var p in places)
            {
                if (Contains(p.name, q) || Contains(p.id, q) || Contains(p.category, q)) found.Add(p);
            }

            found.Sort((a, b) =>
            {
                var stop = (a.kind == "정류장" ? 0 : 1).CompareTo(b.kind == "정류장" ? 0 : 1);
                return stop != 0 ? stop : string.Compare(a.name, b.name, StringComparison.Ordinal);
            });
            if (found.Count > limit) found.RemoveRange(limit, found.Count - limit);
            return found;
        }

        private static bool Contains(string value, string term) =>
            value != null && value.IndexOf(term, StringComparison.OrdinalIgnoreCase) >= 0;

        /// <summary>Route finder reference of a yard point (map click), as the ERP expects it.</summary>
        public static string PointRef(Vector2 yard) =>
            "xy:" + yard.x.ToString("0.0", CultureInfo.InvariantCulture) + "," + yard.y.ToString("0.0", CultureInfo.InvariantCulture);

        /// <summary>Local time of the yard (Asia/Seoul, no daylight saving) as HH:MM.</summary>
        public static string YardNow() => DateTime.UtcNow.AddHours(9).ToString("HH:mm", CultureInfo.InvariantCulture);
    }

    /// <summary>
    /// The ERP spatial and shuttle documents for the twin: the shipped snapshot first, then the ERP (same server and
    /// token as <see cref="YardDataSource"/>). Route requests always go to the ERP so the portal and the twin show the
    /// same answer. Raises <see cref="Changed"/> on the main thread.
    /// </summary>
    public sealed class YardSpatialSource
    {
        private int _generation;

        public SpatialNetworkDoc Spatial { get; private set; } = new SpatialNetworkDoc();
        public ShuttleNetworkDoc Shuttle { get; private set; } = new ShuttleNetworkDoc();
        public ShuttleScheduleDoc Schedule { get; private set; } = new ShuttleScheduleDoc();

        /// <summary>Vehicle states at any time from the day's trips (rebuilt when the data changes).</summary>
        public ShuttleSimulation Fleet { get; private set; } = new ShuttleSimulation(new ShuttleNetworkDoc(), null);
        public bool Live { get; private set; }
        public string Detail { get; private set; } = "공간 데이터 없음";
        public event Action Changed;

        public static bool CanRoute => !string.IsNullOrEmpty(YardDataSource.ErpUrl);

        public void LoadSnapshot()
        {
            var asset = Resources.Load<TextAsset>(YardSpatial.SnapshotResource);
            if (asset == null) return;
            try
            {
                var snapshot = YardSpatial.ParseSnapshot(asset.text);
                Spatial = snapshot.spatial_network;
                Shuttle = snapshot.shuttle_network;
                Schedule = snapshot.shuttle_schedule;
                Fleet = new ShuttleSimulation(Shuttle, Schedule.trips);
                Detail = "공간 데이터 스냅샷 " + (snapshot.exported_at ?? string.Empty);
            }
            catch (FormatException exception)
            {
                Debug.LogWarning("[ShipyardTwin] " + exception.Message);
            }
            finally
            {
                Resources.UnloadAsset(asset);
            }
        }

        public async void Refresh()
        {
            var url = YardDataSource.ErpUrl;
            if (string.IsNullOrEmpty(url)) return;
            var generation = ++_generation;
            try
            {
                var spatial = YardSpatial.ParseSpatial(await Get(url, "spatial_network", CancellationToken.None));
                var shuttle = YardSpatial.ParseShuttle(await Get(url, "shuttle_network", CancellationToken.None));
                ShuttleScheduleDoc schedule;
                try
                {
                    schedule = YardSpatial.ParseSchedule(JsonUtility.FromJson<ShuttleScheduleDoc>(await Get(url, "shuttle_schedule", CancellationToken.None)));
                }
                catch (NetworkException error) when (error.StatusCode == 404)
                {
                    schedule = Schedule;   // an older ERP without the operation model: keep the shipped trips
                }

                if (generation != _generation) return;
                Spatial = spatial;
                Shuttle = shuttle;
                Schedule = schedule;
                Fleet = new ShuttleSimulation(Shuttle, Schedule.trips);
                Live = true;
                Detail = "ERP 공간 데이터 · " + DateTime.Now.ToString("HH:mm") + " 조회";
            }
            catch (Exception exception)
            {
                if (generation != _generation) return;
                Debug.LogWarning("[ShipyardTwin] ERP spatial query failed: " + exception.GetType().Name + ": " + exception.Message);
                Detail = "ERP 공간 데이터 조회 실패 · " + (Spatial.links.Length > 0 ? "스냅샷 표시" : "표시할 도로망 없음");
            }

            Changed?.Invoke();
        }

        /// <summary>GET /api/route; throws <see cref="InvalidOperationException"/> with the ERP's message on a refusal.</summary>
        public async Task<RouteResult> Route(string from, string to, string at, CancellationToken cancel)
        {
            var url = YardDataSource.ErpUrl;
            if (string.IsNullOrEmpty(url)) throw new InvalidOperationException("ERP에 연결되지 않아 길찾기를 쓸 수 없습니다.");
            var query = "route?from=" + Uri.EscapeDataString(from) + "&to=" + Uri.EscapeDataString(to) + "&mode=all" +
                        (string.IsNullOrEmpty(at) ? string.Empty : "&at=" + Uri.EscapeDataString(at));
            try
            {
                return YardSpatial.ParseRoute(await Get(url, query, cancel));
            }
            catch (NetworkException error) when (error.StatusCode == 400 && error.Response != null)
            {
                var message = JsonUtility.FromJson<ErrorBody>(error.Response.Body)?.error;
                throw new InvalidOperationException(string.IsNullOrEmpty(message) ? "경로를 찾지 못했습니다." : message);
            }
            catch (NetworkException error)
            {
                throw new InvalidOperationException(error.StatusCode == 401 ? "로그인이 필요합니다." :
                    error.StatusCode == 403 ? "공간 데이터 조회 권한이 없습니다." :
                    error.StatusCode == 404 ? "ERP에 길찾기 기능이 없습니다(ERP 재시작 필요)." : "ERP에 연결하지 못했습니다.");
            }
        }

        private static async Task<string> Get(string url, string route, CancellationToken cancel)
        {
            var client = new RestClient(new UnityWebRequestTransport(), new RestClientOptions { Timeout = TimeSpan.FromSeconds(12), MaxRetries = 0 });
            var request = new HttpRequest(HttpMethod.Get, url + "/api/" + route);
            var token = YardDataSource.Token;
            if (!string.IsNullOrEmpty(token)) request.Headers["Authorization"] = "Bearer " + token;
            return (await client.SendAsync(request, cancel)).Body;
        }

        [Serializable]
        private sealed class ErrorBody
        {
            public string error;
        }
    }
}
