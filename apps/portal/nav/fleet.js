// Vehicle simulation: port of apps/erp/shuttle_sim.py (Fleet.state) over the trips the ERP sends in
// GET /api/shuttle_schedule. Pure and deterministic; checked against shared/contracts/fixtures/shuttle_sim_vectors.json
// (nav/fleet.test.mjs) so the map, the twin and the ERP agree on where every bus is at a given minute.

export const ACCEL_SHARE = 0.15, APPROACH_SHARE = 0.85;

export function travelled(u, a = ACCEL_SHARE) {
  u = Math.max(0, Math.min(1, u));
  const top = 1 / (1 - a);
  if (u < a) return top * u * u / (2 * a);
  if (u > 1 - a) return 1 - top * (1 - u) ** 2 / (2 * a);
  return top * (a / 2 + u - a);
}

export function speedShare(u, a = ACCEL_SHARE) {
  u = Math.max(0, Math.min(1, u));
  const top = 1 / (1 - a);
  return top * (u < a ? u / a : u > 1 - a ? (1 - u) / a : 1);
}

/** Point and heading on a polyline at a share of its length (shuttle_sim.along). */
export function along(path, share) {
  const lengths = path.slice(1).map((p, i) => Math.hypot(p[0] - path[i][0], p[1] - path[i][1]));
  let left = lengths.reduce((a, b) => a + b, 0) * Math.max(0, Math.min(1, share));
  for (let i = 0; i < lengths.length; i++) {
    if (left <= lengths[i] || i === lengths.length - 1) {
      const k = lengths[i] ? Math.min(1, left / lengths[i]) : 0, a = path[i], b = path[i + 1];
      return {x: a[0] + (b[0] - a[0]) * k, y: a[1] + (b[1] - a[1]) * k,
        heading: ((Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI) % 360 + 360) % 360};
    }
    left -= lengths[i];
  }
  return {x: path[0][0], y: path[0][1], heading: 0};
}

export function direction(route, back) {
  const ids = back ? [...route.stops].reverse() : [...route.stops];
  const legs = back ? [...route.legs].reverse().map(l => ({...l, from: l.to, to: l.from, path: [...l.path].reverse()})) : route.legs;
  return {ids, legs};
}

function upperBound(list, value) {
  let lo = 0, hi = list.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (list[mid] <= value) lo = mid + 1; else hi = mid; }
  return lo;
}

export class Fleet {
  /** network: GET /api/shuttle_network; trips: GET /api/shuttle_schedule trips. */
  constructor(network, trips) {
    this.routes = new Map(network.routes.filter(r => r.legs.length).map(r => [r.id, r]));
    this.stops = new Map(network.stops.map(s => [s.id, s]));
    this.vehicles = new Map(network.vehicles.map(v => [v.id, v]));
    this.trips = trips;
    this.byVehicle = new Map();
    for (const trip of trips) if (trip.vehicle) {
      if (!this.byVehicle.has(trip.vehicle)) this.byVehicle.set(trip.vehicle, []);
      this.byVehicle.get(trip.vehicle).push(trip);
    }
    this.starts = new Map([...this.byVehicle].map(([k, list]) => [k, list.map(t => t.stops[0].dep)]));
    this.directions = new Map();
  }

  legs(trip) {
    const key = trip.route + (trip.back ? 'R' : 'F');
    if (!this.directions.has(key)) this.directions.set(key, direction(this.routes.get(trip.route), trip.back).legs);
    return this.directions.get(key);
  }

  stopXY(id) { const s = this.stops.get(id); return [Number(s.x), Number(s.y)]; }

  headingAtStop(trip, index) {
    const legs = this.legs(trip);
    return index < legs.length ? along(legs[index].path, 0).heading : along(legs[legs.length - 1].path.slice(-2), 1).heading;
  }

  state(id, now) {
    const vehicle = this.vehicles.get(id);
    const base = {vehicle: id, route: vehicle.route ?? null, trip: null, x: null, y: null, heading: null, speed: 0,
      next_stop: null, next_arrival: null, stop: null};
    if (vehicle.service_status === '정비') return {...base, state: '정비'};
    const trips = this.byVehicle.get(id);
    if (!trips) return {...base, state: vehicle.service_status === '대기' ? '대기' : '미배정'};
    const i = upperBound(this.starts.get(id), now) - 1;
    if (i < 0) {
      const first = trips[0], [x, y] = this.stopXY(first.stops[0].stop);
      return {...base, state: '운행 전', route: first.route, trip: first.id, x, y, heading: this.headingAtStop(first, 0),
        stop: first.stops[0].stop, next_stop: first.stops[1].stop, next_departure: first.stops[0].dep};
    }
    const trip = trips[i], stops = trip.stops;
    if (now >= stops[stops.length - 1].arr) {
      const following = trips[i + 1], [x, y] = this.stopXY(stops[stops.length - 1].stop);
      return {...base, state: following ? '회차 대기' : '운행 종료', route: trip.route, trip: trip.id, x, y,
        heading: this.headingAtStop(trip, stops.length - 1), stop: stops[stops.length - 1].stop,
        next_stop: following ? following.stops[1].stop : null, next_departure: following ? following.stops[0].dep : null};
    }
    const legs = this.legs(trip);
    for (let k = 0; k < stops.length - 1; k++) {
      const here = stops[k], there = stops[k + 1];
      if (now < here.dep) {
        const [x, y] = this.stopXY(here.stop);
        return {...base, state: '정차', route: trip.route, trip: trip.id, x, y, heading: this.headingAtStop(trip, k),
          stop: here.stop, next_stop: there.stop, next_arrival: there.arr, next_departure: here.dep};
      }
      if (now < there.arr) {
        const u = (now - here.dep) / (there.arr - here.dep), p = along(legs[k].path, travelled(u));
        const speed = speedShare(u) * legs[k].length_m / Math.max(1e-6, there.arr - here.dep) * 60 / 1000;
        return {...base, state: u < ACCEL_SHARE ? '출발' : u > APPROACH_SHARE ? '정류장 접근' : '운행 중', route: trip.route,
          trip: trip.id, x: p.x, y: p.y, heading: p.heading, speed: Math.round(speed * 100) / 100, next_stop: there.stop,
          next_arrival: there.arr};
      }
    }
    const [x, y] = this.stopXY(stops[stops.length - 1].stop);
    return {...base, state: '운행 종료', x, y};
  }

  states(now) { return [...this.vehicles.keys()].sort().map(id => this.state(id, now)); }

  /** Upcoming arrivals at a stop after `now`: [{trip, route, vehicle, arr, dep, back}] sorted by arrival. */
  arrivals(stop, now, limit = 4) {
    const out = [];
    for (const trip of this.trips) {
      const i = trip.stops.findIndex(s => s.stop === stop);
      if (i < 0 || i === trip.stops.length - 1 || trip.stops[i].dep < now) continue;
      out.push({trip, route: trip.route, vehicle: trip.vehicle, arr: trip.stops[i].arr, dep: trip.stops[i].dep, back: trip.back,
        headsign: trip.stops[trip.stops.length - 1].stop});
    }
    return out.sort((a, b) => a.dep - b.dep).slice(0, limit);
  }
}

// Moving 'states' are the travelling phases; the map animates these, everything else stands still.
export const MOVING = new Set(['출발', '운행 중', '정류장 접근']);
