"""Deterministic yard shuttle operation from the ERP shuttle data: vehicle trips and vehicle state at any time.

Pure module (plain dicts in, plain dicts out) shared by the ERP API, the route finder (routing.py) and, as ports
checked against the same vectors, the portal map (siws-nav/fleet.js) and the twin (ShuttleSimulation.cs).
Times are minutes after local midnight (Asia/Seoul, floats); positions are ERP yard metres.

A vehicle with an operation plan (shuttle_vehicle_plans) leaves its start terminal at the plan's first departure,
runs the route to the other terminal stopping dwell_sec at every intermediate stop, turns round there for
layover_min, runs back, and so on while a departure falls before the plan's last departure. Vehicles under
maintenance (정비) or standby (대기) do not run. A route without any running plan falls back to its published
timetable (first/last departure every headway_min, no vehicle). The same data and time always give the same state.
"""

import bisect
import math

DEFAULT_DWELL_SEC = 30          # assumed when shuttle_route_stops.dwell_sec is empty
DEFAULT_LAYOVER_MIN = 3         # assumed when a plan has no layover
ACCEL_SHARE = 0.15              # share of a leg's running time spent pulling away and braking
APPROACH_SHARE = 0.85           # from here on the bus is approaching the next stop
RUNNING = '운행'


def clock(text):
    hours, minutes = (int(v) for v in text.split(':'))
    return hours * 60 + minutes


def hhmm(minutes):
    m = int(round(minutes)) % 1440
    return f'{m // 60:02d}:{m % 60:02d}'


def dwell_minutes(leg):
    seconds = leg.get('dwell_sec')
    return (DEFAULT_DWELL_SEC if seconds is None else seconds) / 60.0


def direction(route, back):
    """Stop order and legs (paths in travel order) of one direction; leg k runs ids[k] → ids[k + 1]."""
    ids = list(reversed(route['stops'])) if back else list(route['stops'])
    legs = list(route['legs'])
    if back:
        legs = [{**leg, 'from': leg['to'], 'to': leg['from'], 'path': list(reversed(leg['path']))} for leg in reversed(legs)]
    return ids, legs


def run_trip(route, back, depart, vehicle=None, basis='운행 계획'):
    """One trip from a terminal at `depart`: stop times with dwell at intermediate stops."""
    ids, legs = direction(route, back)
    stops = [{'stop': ids[0], 'arr': depart, 'dep': depart}]
    t = depart
    for k, leg in enumerate(legs):
        t += leg['run_min']
        last = k == len(legs) - 1
        # The dwell of a stop is stored on the leg that arrives there in the route's forward order.
        dwell = 0.0 if last else dwell_minutes(route['legs'][(len(legs) - 1 - (k + 1)) if back else k])
        stops.append({'stop': ids[k + 1], 'arr': t, 'dep': t + dwell})
        t += dwell
    return {'route': route['id'], 'back': back, 'vehicle': vehicle, 'basis': basis, 'stops': stops}


def build_trips(shuttle):
    """All trips of the day, ordered by departure; each gets a stable id route-direction-HHMM-vehicle."""
    routes = {r['id']: r for r in shuttle.get('routes', []) if r.get('legs')}
    vehicles = {v['id']: v for v in shuttle.get('vehicles', [])}
    trips = []
    planned = set()
    for plan in sorted(shuttle.get('plans', []), key=lambda p: p['vehicle']):
        vehicle = vehicles.get(plan['vehicle'])
        route = routes.get(plan['route'])
        if not vehicle or not route or vehicle.get('service_status') != RUNNING:
            continue
        planned.add(route['id'])
        back = plan['start_stop'] == route['stops'][-1] and plan['start_stop'] != route['stops'][0]
        t, last = clock(plan['first_departure']), clock(plan['last_departure'])
        layover = DEFAULT_LAYOVER_MIN if plan.get('layover_min') is None else plan['layover_min']
        while t <= last + 1e-9:
            trip = run_trip(route, back, t, plan['vehicle'], plan.get('data_basis') or '가정')
            trips.append(trip)
            t = trip['stops'][-1]['arr'] + layover
            back = not back
    for route in routes.values():
        if route['id'] in planned:
            continue
        first, last = clock(route['first_departure']), clock(route['last_departure'])
        for back in (False, True):
            t = first
            while t <= last + 1e-9:
                trips.append(run_trip(route, back, t, None, '시간표'))
                t += route['headway_min']
    trips.sort(key=lambda trip: (trip['stops'][0]['dep'], trip['route'], trip['back'], trip['vehicle'] or ''))
    for trip in trips:
        trip['id'] = f"{trip['route']}-{'R' if trip['back'] else 'F'}-{hhmm(trip['stops'][0]['dep']).replace(':', '')}" + \
                     (f"-{trip['vehicle']}" if trip['vehicle'] else '')
    return trips


def schedule(shuttle):
    """The day's operation for clients: trips (stop times) plus per-route service summary and assumptions."""
    trips = build_trips(shuttle)
    routes = []
    for route in shuttle.get('routes', []):
        own = [t for t in trips if t['route'] == route['id']]
        starts = sorted(t['stops'][0]['dep'] for t in own if not t['back'])
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        vehicles = sorted({t['vehicle'] for t in own if t['vehicle']})
        routes.append({'route': route['id'], 'vehicles': vehicles, 'trips': len(own),
                       'basis': own[0]['basis'] if own else None,
                       'published_headway_min': route['headway_min'],
                       'effective_headway_min': round(sum(gaps) / len(gaps), 1) if gaps else None})
    assumptions = []
    if any(leg.get('dwell_sec') is None for route in shuttle.get('routes', []) for leg in route.get('legs', [])):
        assumptions.append(f'정차 시간이 등록되지 않은 정류장은 {DEFAULT_DWELL_SEC}초로 가정합니다.')
    if any((p.get('data_basis') or '가정') == '가정' for p in shuttle.get('plans', [])):
        assumptions.append('차량 운행 계획(첫 출발·회차 시간)은 가정 데이터입니다(ERP 관리 › 야드 셔틀 › 차량 운행 계획).')
    return {'version': 1, 'timezone': shuttle.get('timezone', 'Asia/Seoul'), 'unit': 'minutes after midnight',
            'accel_share': ACCEL_SHARE, 'approach_share': APPROACH_SHARE, 'routes': routes, 'trips': trips,
            'assumptions': assumptions}


# --- position -------------------------------------------------------------------------------------

def travelled(u, a=ACCEL_SHARE):
    """Share of a leg's distance covered at share u of its running time: trapezoid speed (pull away, cruise, brake)."""
    u = max(0.0, min(1.0, u))
    top = 1.0 / (1.0 - a)
    if u < a:
        return top * u * u / (2 * a)
    if u > 1 - a:
        return 1 - top * (1 - u) ** 2 / (2 * a)
    return top * (a / 2 + u - a)


def speed_share(u, a=ACCEL_SHARE):
    """Speed at share u of a leg's running time, relative to the leg's average speed."""
    u = max(0.0, min(1.0, u))
    top = 1.0 / (1.0 - a)
    return top * (u / a if u < a else (1 - u) / a if u > 1 - a else 1.0)


def along(path, share):
    """Point and heading (deg, from yard +x toward +y) at a share of a polyline's length."""
    lengths = [math.dist(a, b) for a, b in zip(path, path[1:])]
    total = sum(lengths)
    left = total * max(0.0, min(1.0, share))
    for i, piece in enumerate(lengths):
        if left <= piece or i == len(lengths) - 1:
            k = min(1.0, left / piece) if piece else 0.0
            a, b = path[i], path[i + 1]
            return ((a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k),
                    math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360)
        left -= piece
    return tuple(path[0]), 0.0


class Fleet:
    """Vehicle states at any time from the day's trips (built once per data change)."""

    def __init__(self, shuttle, trips=None):
        self.routes = {r['id']: r for r in shuttle.get('routes', []) if r.get('legs')}
        self.stops = {s['id']: s for s in shuttle.get('stops', [])}
        self.vehicles = {v['id']: v for v in shuttle.get('vehicles', [])}
        self.plans = {p['vehicle']: p for p in shuttle.get('plans', [])}
        self.trips = trips if trips is not None else build_trips(shuttle)
        self.by_vehicle = {}
        for trip in self.trips:
            if trip['vehicle']:
                self.by_vehicle.setdefault(trip['vehicle'], []).append(trip)
        self.starts = {key: [t['stops'][0]['dep'] for t in trips] for key, trips in self.by_vehicle.items()}

    def _stop_xy(self, stop):
        s = self.stops[stop]
        return (float(s['x']), float(s['y']))

    def _heading_at_stop(self, trip, index):
        _, legs = direction(self.routes[trip['route']], trip['back'])
        leg = legs[min(index, len(legs) - 1)] if index < len(legs) else legs[-1]
        path = leg['path'] if index < len(legs) else leg['path'][-2:]
        return along(path, 0.0 if index < len(legs) else 1.0)[1]

    def state(self, vehicle_id, now):
        vehicle = self.vehicles[vehicle_id]
        base = {'vehicle': vehicle_id, 'route': vehicle.get('route'), 'trip': None, 'x': None, 'y': None,
                'heading': None, 'speed': 0.0, 'next_stop': None, 'next_arrival': None, 'stop': None}
        if vehicle.get('service_status') == '정비':
            return {**base, 'state': '정비'}
        trips = self.by_vehicle.get(vehicle_id)
        if not trips:
            return {**base, 'state': '대기' if vehicle.get('service_status') == '대기' else '미배정'}
        i = bisect.bisect_right(self.starts[vehicle_id], now) - 1
        if i < 0:
            first = trips[0]
            x, y = self._stop_xy(first['stops'][0]['stop'])
            return {**base, 'state': '운행 전', 'route': first['route'], 'trip': first['id'], 'x': x, 'y': y,
                    'heading': self._heading_at_stop(first, 0), 'stop': first['stops'][0]['stop'],
                    'next_stop': first['stops'][1]['stop'], 'next_departure': first['stops'][0]['dep']}
        trip = trips[i]
        stops = trip['stops']
        if now >= stops[-1]['arr']:
            x, y = self._stop_xy(stops[-1]['stop'])
            following = trips[i + 1] if i + 1 < len(trips) else None
            return {**base, 'state': '회차 대기' if following else '운행 종료', 'route': trip['route'], 'trip': trip['id'],
                    'x': x, 'y': y, 'heading': self._heading_at_stop(trip, len(stops) - 1), 'stop': stops[-1]['stop'],
                    'next_stop': following['stops'][1]['stop'] if following else None,
                    'next_departure': following['stops'][0]['dep'] if following else None}
        _, legs = direction(self.routes[trip['route']], trip['back'])
        for k in range(len(stops) - 1):
            here, there = stops[k], stops[k + 1]
            if now < here['dep']:   # dwelling at an intermediate stop
                x, y = self._stop_xy(here['stop'])
                return {**base, 'state': '정차', 'route': trip['route'], 'trip': trip['id'], 'x': x, 'y': y,
                        'heading': self._heading_at_stop(trip, k), 'stop': here['stop'], 'next_stop': there['stop'],
                        'next_arrival': there['arr'], 'next_departure': here['dep']}
            if now < there['arr']:
                u = (now - here['dep']) / (there['arr'] - here['dep'])
                (x, y), heading = along(legs[k]['path'], travelled(u))
                speed = speed_share(u) * legs[k]['length_m'] / max(1e-6, there['arr'] - here['dep']) * 60 / 1000
                phase = '출발' if u < ACCEL_SHARE else '정류장 접근' if u > APPROACH_SHARE else '운행 중'
                return {**base, 'state': phase, 'route': trip['route'], 'trip': trip['id'], 'x': x, 'y': y,
                        'heading': heading, 'speed': round(speed, 2), 'next_stop': there['stop'],
                        'next_arrival': there['arr']}
        x, y = self._stop_xy(stops[-1]['stop'])
        return {**base, 'state': '운행 종료', 'x': x, 'y': y}

    def states(self, now):
        return [self.state(key, now) for key in sorted(self.vehicles)]
