// Navigation state: where a traveller following one ERP route option (GET /api/route) is at a simulation time.
// Pure function of (option, minutes, fleet): walking legs at constant pace, waiting at the stop until the planned
// trip leaves, riding with the very bus of that trip (fleet state, so the rider and the bus never drift apart),
// then the final walk. The HUD, the map markers and the camera all read this one state.

import {measure, pointAt, locate} from './spatial.js';
import {travelled} from './fleet.js';

export const PHASE_LABEL = {
  ready: '출발 전', walking: '도보 이동', waiting: '셔틀 대기', riding: '셔틀 탑승', alighting: '하차', driving: '차량 이동',
  arrived: '도착',
};
const ALIGHT_MIN = 0.4;   // the first 24 s of the walk after a ride are shown as "하차"

export class NavigationSession {
  constructor(option) {
    this.option = option;
    let before = 0;
    this.legs = option.legs.map((leg, i) => {
      const path = leg.path ?? [];
      const m = measure(path);
      const item = {leg, index: i, path, m, start: before, length: leg.kind === 'wait' ? 0 : (leg.distance_m ?? m.total)};
      if (leg.kind === 'ride') {
        // Where each stop of the ride lies along its path, for the stop-to-stop motion between them.
        item.stopAt = leg.stop_times.map(st => {
          const stop = st.stop === leg.board?.ref?.slice(5) ? leg.board : st.stop === leg.alight?.ref?.slice(5) ? leg.alight : null;
          return stop ? locate(path, [stop.x, stop.y], m).along : null;
        });
        const known = item.stopAt.map((v, k) => v ?? (k / (item.stopAt.length - 1)) * m.total);
        for (let k = 1; k < known.length; k++) known[k] = Math.max(known[k], known[k - 1]);
        item.stopAt = known;
      }
      before += item.length;
      return item;
    });
    this.total = before;
  }

  /** Stop coordinates are only known for the board/alight stops in the option; intermediate ones are spaced evenly. */
  setStopPositions(stops) {
    for (const item of this.legs) {
      if (item.leg.kind !== 'ride') continue;
      item.stopAt = item.leg.stop_times.map((st, k) => {
        const s = stops.get(st.stop);
        return s ? locate(item.path, [Number(s.x), Number(s.y)], item.m).along : item.stopAt[k];
      });
      for (let k = 1; k < item.stopAt.length; k++) item.stopAt[k] = Math.max(item.stopAt[k], item.stopAt[k - 1]);
    }
  }

  at(t, fleet = null) {
    const o = this.option;
    const done = (item, along) => item.start + Math.max(0, Math.min(item.length, along));
    const base = {t, eta: o.t1, remaining_min: Math.max(0, o.t1 - t), total_m: this.total, share: Math.max(0, Math.min(1, (t - o.t0) / Math.max(1e-6, o.t1 - o.t0)))};
    if (t < o.t0) {
      const first = this.legs.find(l => l.path.length) ?? this.legs[0];
      const p = pointAt(first.path, 0, first.m);
      return {...base, phase: 'ready', item: first, x: p.x, y: p.y, heading: p.heading, travelled_m: 0, remaining_m: this.total};
    }
    if (t >= o.t1) {
      const last = [...this.legs].reverse().find(l => l.path.length) ?? this.legs[this.legs.length - 1];
      const p = pointAt(last.path, last.m.total, last.m);
      return {...base, phase: 'arrived', item: last, x: p.x, y: p.y, heading: p.heading, travelled_m: this.total, remaining_m: 0, share: 1};
    }
    const index = Math.max(0, this.legs.findIndex(l => t >= l.leg.t0 && t < l.leg.t1));
    const item = this.legs[index], leg = item.leg;
    const u = (t - leg.t0) / Math.max(1e-6, leg.t1 - leg.t0);
    let along = 0, p, phase, extra = {};
    if (leg.kind === 'wait') {
      const ride = this.legs[index + 1];
      p = pointAt(ride.path, 0, ride.m);
      phase = 'waiting';
      const bus = fleet && leg.vehicle ? fleet.state(leg.vehicle.id, t) : null;
      extra = {departs_in: leg.t1 - t, bus, ride: ride.leg};
    } else if (leg.kind === 'ride') {
      const times = leg.stop_times;
      let k = 0;
      while (k < times.length - 2 && t >= times[k + 1].arr) k++;
      const here = times[k], there = times[k + 1];
      if (t < here.dep && k > 0) along = item.stopAt[k];
      else {
        const v = (t - here.dep) / Math.max(1e-6, there.arr - here.dep);
        along = item.stopAt[k] + (item.stopAt[k + 1] - item.stopAt[k]) * travelled(Math.min(1, Math.max(0, v)));
      }
      p = pointAt(item.path, along, item.m);
      const bus = fleet && leg.vehicle ? fleet.state(leg.vehicle.id, t) : null;
      if (bus && bus.trip === leg.trip && bus.x !== null) {
        // The rider is in the bus: take its exact pose (same simulation), and its distance along the ride path.
        p = {x: bus.x, y: bus.y, heading: bus.heading};
        along = locate(item.path, [bus.x, bus.y], item.m).along;
      }
      const next = times.findIndex(s => s.arr > t + 1e-6);
      phase = 'riding';
      extra = {bus, next_stop: next >= 0 ? times[next] : null, stops_left: times.length - 1 - Math.max(next, 1) + 1,
        alight: times[times.length - 1]};
    } else {
      along = u * item.m.total;
      p = pointAt(item.path, along, item.m);
      const afterRide = index > 0 && this.legs[index - 1].leg.kind === 'ride';
      phase = leg.kind === 'drive' ? 'driving' : afterRide && t - leg.t0 < ALIGHT_MIN ? 'alighting' : 'walking';
      extra = {leg_remaining_m: Math.max(0, item.m.total - along)};
    }
    const travelledM = done(item, along);
    return {...base, phase, item, index, x: p.x, y: p.y, heading: p.heading, travelled_m: travelledM,
      remaining_m: Math.max(0, this.total - travelledM), leg_end: leg.t1, ...extra};
  }

  /** Distance along the whole route of every leg boundary (for the progress bar ticks). */
  boundaries() { return this.legs.map(l => ({kind: l.leg.kind, at: l.start, length: l.length})); }
}
