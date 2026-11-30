"""Yard route finding over the shared spatial data: walking, driving and walking + shuttle (earliest arrival).

Pure module: it only takes the documents of GET /api/spatial_network and GET /api/shuttle_network (plain dicts) and
returns plain dicts, so the ERP, scripts and tests share it. Coordinates are ERP yard metres, times minutes after
local midnight (Asia/Seoul), speeds km/h on links and WALK_M_PER_MIN on foot. See docs/spatial-routing.md.

Only registered road links and access connectors are walked or driven; shuttle legs whose path is a straight estimate
are never ridden.
"""

import bisect
import heapq
import math

import shuttle_sim

WALK_M_PER_MIN = 70.0          # 4.2 km/h
DEFAULT_SPEED_KMH = 20
SNAP_LIMIT_M = 150.0           # a map click farther than this from a usable road is refused
MAX_RIDES = 3
ROAD_PATH = '야드 도로'
ACCESS_MODES = {'전체': {'walk', 'vehicle'}, '보행 전용': {'walk'}, '차량 전용': {'vehicle'}, '통행 금지': set()}
MODES = ('all', 'walk', 'shuttle', 'vehicle')
LABELS = {'walk': '도보', 'shuttle': '도보 + 셔틀', 'vehicle': '차량'}


class RouteError(ValueError):
    """A request the network cannot answer (unknown place, no road nearby, no path)."""


def hhmm(minutes):
    m = int(round(minutes)) % 1440
    return f'{m // 60:02d}:{m % 60:02d}'


def parse_time(text):
    try:
        hours, minutes = (int(v) for v in text.split(':'))
    except (ValueError, AttributeError):
        raise RouteError('출발 시각은 HH:MM으로 입력하세요.') from None
    if not (0 <= hours < 24 and 0 <= minutes < 60):
        raise RouteError('출발 시각은 HH:MM으로 입력하세요.')
    return hours * 60 + minutes


def length(points):
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def allowed(link, mode):
    """Whether `mode` ('walk' or 'vehicle') may use the link, and in which directions: (forward, backward)."""
    if mode not in ACCESS_MODES.get(link.get('access') or '전체', set()):
        return False, False
    if mode == 'walk':
        return True, True   # one-way rules are for vehicles
    direction = link.get('direction') or '양방향'
    return direction in ('양방향', '정방향'), direction in ('양방향', '역방향')


def _project(p, a, b):
    ab = (b[0] - a[0], b[1] - a[1])
    span = ab[0] ** 2 + ab[1] ** 2
    t = 0.0 if span == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / span))
    return t, (a[0] + ab[0] * t, a[1] + ab[1] * t)


class Router:
    def __init__(self, spatial, shuttle=None, walk_m_per_min=WALK_M_PER_MIN):
        self.walk = walk_m_per_min
        self.nodes = {n['id']: (float(n['x']), float(n['y'])) for n in spatial.get('nodes', [])}
        self.node_names = {n['id']: n.get('name') or '' for n in spatial.get('nodes', [])}
        self.links = []
        for link in spatial.get('links', []):
            if link['from_node'] not in self.nodes or link['to_node'] not in self.nodes:
                continue
            path = [tuple(p) for p in link.get('path') or []] or [self.nodes[link['from_node']], self.nodes[link['to_node']]]
            self.links.append({**link, 'path': path, 'length_m': length(path)})
        self.places = {p['ref']: p for p in spatial.get('places', [])}
        self.access = {}
        for row in spatial.get('access', []):
            if row['node'] in self.nodes:
                self.access.setdefault((row['target_type'], row['target']), []).append(row)
        self.stops = {s['id']: s for s in (shuttle or {}).get('stops', [])}
        self.routes = [r for r in (shuttle or {}).get('routes', []) if r.get('legs')]
        self.vehicle_names = {v['id']: v['name'] for v in (shuttle or {}).get('vehicles', [])}
        # Departures come from the day's trips (vehicle operation plans, else the published timetable): shuttle_sim.py.
        self.trips = {}
        for trip in shuttle_sim.build_trips(shuttle or {}):
            self.trips.setdefault((trip['route'], trip['back']), []).append(trip)
        self.departures = {key: [[t['stops'][i]['dep'] for t in trips] for i in range(len(trips[0]['stops']))]
                           for key, trips in self.trips.items()}
        self.graph = {mode: self._graph(mode) for mode in ('walk', 'vehicle')}
        # Shuttle legs are ridden only where their path runs over links a vehicle may use in that direction.
        self.blocked = set()
        for route in self.routes:
            for leg in route['legs']:
                for back in (False, True):
                    path = [tuple(p) for p in leg['path']]
                    if not self._drivable(path[::-1] if back else path):
                        self.blocked.add((route['id'], leg['from'], leg['to'], back))

    # --- graph ---------------------------------------------------------------------------------
    def _graph(self, mode):
        """Adjacency {vertex: [(vertex, minutes, metres, path, kind, link id)]} over nodes ('n:'), stops ('s:')."""
        graph = {}

        def add(u, v, metres, minutes, path, kind, link_id=None):
            graph.setdefault(u, []).append((v, minutes, metres, path, kind, link_id))

        for link in self.links:
            forward, backward = allowed(link, mode)
            speed = self.walk if mode == 'walk' else (link.get('speed_kmh') or DEFAULT_SPEED_KMH) * 1000 / 60
            minutes = link['length_m'] / speed
            kind = 'walk' if mode == 'walk' else 'drive'
            u, v = 'n:' + link['from_node'], 'n:' + link['to_node']
            if forward:
                add(u, v, link['length_m'], minutes, link['path'], kind, link['id'])
            if backward:
                add(v, u, link['length_m'], minutes, link['path'][::-1], kind, link['id'])
        for (target_type, target), rows in self.access.items():
            if target_type != '정류장' or target not in self.stops:
                continue
            for row in rows:
                stop = self.stops[target]
                path = [(float(stop['x']), float(stop['y'])), (float(row['x']), float(row['y'])), self.nodes[row['node']]]
                metres = length(path)
                add('s:' + target, 'n:' + row['node'], metres, metres / self.walk, path, 'walk')
                add('n:' + row['node'], 's:' + target, metres, metres / self.walk, path[::-1], 'walk')
        return graph

    def _drivable(self, path):
        """A polyline runs over vehicle links in allowed directions: points every 4 m along each piece longer than an
        access connector must lie within 1 m of such a link segment heading the same way."""
        for p, q in zip(path, path[1:]):
            span = math.dist(p, q)
            if span <= 5.0:
                continue
            heading = ((q[0] - p[0]) / span, (q[1] - p[1]) / span)
            for k in range(int(span // 4) + 1):
                t = min(1.0, (k * 4 + 2) / span)
                point = (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
                if not self._on_vehicle_link(point, heading):
                    return False
        return True

    def _on_vehicle_link(self, point, heading):
        for link in self.links:
            forward, backward = allowed(link, 'vehicle')
            if not (forward or backward):
                continue
            for a, b in zip(link['path'], link['path'][1:]):
                if math.dist(_project(point, a, b)[1], point) > 1.0:
                    continue
                along = heading[0] * (b[0] - a[0]) + heading[1] * (b[1] - a[1])
                if (forward and along > 0) or (backward and along < 0):
                    return True
        return False

    # --- endpoints -----------------------------------------------------------------------------
    def place(self, ref):
        """{ref, name, x, y} of a place reference (for display)."""
        if ref.startswith('xy:'):
            x, y = self._xy(ref)
            return {'ref': ref, 'name': f'지도 지점 ({x:.0f}, {y:.0f})', 'x': x, 'y': y}
        if ref.startswith('node:'):
            key = ref[5:]
            if key not in self.nodes:
                raise RouteError(f'도로 노드 {key}을(를) 찾을 수 없습니다.')
            x, y = self.nodes[key]
            return {'ref': ref, 'name': self.node_names.get(key) or f'도로 노드 {key}', 'x': x, 'y': y}
        if ref.startswith('stop:') and ref[5:] in self.stops:
            stop = self.stops[ref[5:]]
            return {'ref': ref, 'name': stop['name'], 'x': float(stop['x']), 'y': float(stop['y'])}
        if ref in self.places:
            p = self.places[ref]
            return {'ref': ref, 'name': p['name'], 'x': float(p['x']), 'y': float(p['y'])}
        raise RouteError(f'위치 {ref}을(를) 찾을 수 없습니다. place:·stop:·node:·xy: 형식으로 지정하세요.')

    @staticmethod
    def _xy(ref):
        try:
            x, y = (float(v) for v in ref[3:].split(','))
        except ValueError:
            raise RouteError('지도 지점은 xy:<x>,<y>(야드 m)로 지정하세요.') from None
        if not (math.isfinite(x) and math.isfinite(y)):
            raise RouteError('지도 지점은 xy:<x>,<y>(야드 m)로 지정하세요.')
        return x, y

    def _attach(self, ref, mode, overlay):
        """Edges between the endpoint and the graph: [(vertex, metres, path)] walked from the endpoint (or to it)."""
        point = self.place(ref)
        if ref.startswith('stop:'):
            if ('s:' + ref[5:]) not in self.graph['walk']:
                raise RouteError(f'{point["name"]} 정류장이 도로에 연결되지 않았습니다(관리 › 도로망·공간 › 출입 연결).')
            return point, [('s:' + ref[5:], 0.0, [(point['x'], point['y'])])]
        if ref.startswith('node:'):
            return point, [('n:' + ref[5:], 0.0, [(point['x'], point['y'])])]
        if ref.startswith('place:'):
            rows = self.access.get(('시설', ref[6:]), [])
            if not rows:
                raise RouteError(f'{point["name"]}의 출입구가 도로에 연결되지 않았습니다(관리 › 도로망·공간 › 출입 연결).')
            out = []
            for row in rows:
                path = [(float(row['x']), float(row['y'])), self.nodes[row['node']]]
                out.append(('n:' + row['node'], length(path), path))
            return point, out
        # A map point: the nearest usable link, split there with a temporary vertex.
        p = (point['x'], point['y'])
        best = None
        for link in self.links:
            forward, backward = allowed(link, 'walk' if mode == 'shuttle' else mode)
            if not (forward or backward):
                continue
            path = link['path']
            run = 0.0
            for i, (a, b) in enumerate(zip(path, path[1:])):
                t, q = _project(p, a, b)
                d = math.dist(p, q)
                if best is None or d < best[0]:
                    best = (d, link, i, q, run + math.dist(a, q), forward, backward)
                run += math.dist(a, b)
        if best is None or best[0] > SNAP_LIMIT_M:
            raise RouteError(f'선택한 지점에서 {SNAP_LIMIT_M:.0f} m 안에 다닐 수 있는 도로가 없습니다.')
        distance, link, i, q, along, forward, backward = best
        vertex = 'v:' + ref
        path = link['path']
        head, tail = path[:i + 1] + [q], [q] + path[i + 1:]
        total = link['length_m']
        for graph_mode in ('walk', 'vehicle'):
            fw, bw = allowed(link, graph_mode)
            speed = self.walk if graph_mode == 'walk' else (link.get('speed_kmh') or DEFAULT_SPEED_KMH) * 1000 / 60
            kind = 'walk' if graph_mode == 'walk' else 'drive'
            u, v = 'n:' + link['from_node'], 'n:' + link['to_node']
            edges = overlay.setdefault(graph_mode, {})
            if fw:   # u → P → v
                edges.setdefault(u, []).append((vertex, along / speed, along, head, kind, link['id']))
                edges.setdefault(vertex, []).append((v, (total - along) / speed, total - along, tail, kind, link['id']))
            if bw:   # v → P → u
                edges.setdefault(v, []).append((vertex, (total - along) / speed, total - along, tail[::-1], kind, link['id']))
                edges.setdefault(vertex, []).append((u, along / speed, along, head[::-1], kind, link['id']))
        return point, [(vertex, distance, [p, q])]

    # --- search --------------------------------------------------------------------------------
    def _direction(self, route, back):
        ids = list(reversed(route['stops'])) if back else list(route['stops'])
        legs = list(route['legs'])
        if back:
            legs = [{**leg, 'from': leg['to'], 'to': leg['from'], 'path': list(reversed(leg['path']))} for leg in reversed(legs)]
        legs = [{**leg, 'key': (route['id'], leg['to'], leg['from'], True) if back else (route['id'], leg['from'], leg['to'], False)}
                for leg in legs]
        offsets = [0.0]
        for leg in legs:
            offsets.append(offsets[-1] + leg['run_min'])
        return ids, legs, offsets

    def _rides(self, stop, now):
        """Shuttle edges from a stop at a time: the next trip of each route direction, to every later stop."""
        for route in self.routes:
            for back in (False, True):
                ids, legs, _ = self._direction(route, back)
                key = (route['id'], back)
                if stop not in ids[:-1] or key not in self.trips:
                    continue
                i = ids.index(stop)
                j = bisect.bisect_left(self.departures[key][i], now - 1e-9)
                if j >= len(self.trips[key]):
                    continue
                trip = self.trips[key][j]
                depart = trip['stops'][i]['dep']
                path = [tuple(legs[i]['path'][0])]
                for k in range(i + 1, len(ids)):
                    leg = legs[k - 1]
                    if leg.get('path_source') != ROAD_PATH or leg['key'] in self.blocked:
                        break   # a straight estimate is not a road, a closed or one-way road is not driven
                    path += [tuple(p) for p in leg['path'][1:]]
                    yield ids[k], depart, trip['stops'][k]['arr'], {
                        'route': route, 'headsign': ids[-1], 'stops': ids[i:k + 1], 'path': list(path),
                        'metres': sum(l['length_m'] for l in legs[i:k]), 'trip': trip,
                        'stop_times': trip['stops'][i:k + 1]}

    def _search(self, mode, sources, targets, start, transit, overlay, need_ride=False):
        """Earliest arrival from (vertex, metres, path) sources to target vertices; states carry the ride count."""
        graph = self.graph['vehicle' if mode == 'vehicle' else 'walk']
        extra = overlay.get('vehicle' if mode == 'vehicle' else 'walk', {})
        speed_in = self.walk
        best, previous, heap = {}, {}, []
        for vertex, metres, path in sources:
            state = (vertex, 0)
            t = start + metres / speed_in
            if t < best.get(state, math.inf):
                best[state] = t
                previous[state] = (None, {'kind': 'walk', 'metres': metres, 'path': path, 'start': start, 'end': t})
                heapq.heappush(heap, (t, 0, vertex))
        goal = {v: (metres, path) for v, metres, path in targets}
        found = None
        while heap:
            t, rides, vertex = heapq.heappop(heap)
            if t > best.get((vertex, rides), math.inf) + 1e-9:
                continue
            if vertex in goal and (rides > 0 or not need_ride):
                metres, path = goal[vertex]
                end = t + metres / speed_in
                if found is None or (end, rides) < (found[0], found[1]):
                    found = (end, rides, vertex, metres, path)
            if found is not None and t > found[0]:
                break
            edges = graph.get(vertex, []) + extra.get(vertex, [])
            for v, minutes, metres, path, kind, link_id in edges:
                self._relax(best, previous, heap, (vertex, rides), (v, rides), t, t + minutes,
                            {'kind': kind, 'metres': metres, 'path': path, 'link': link_id})
            if transit and vertex.startswith('s:') and rides < MAX_RIDES:
                for alight, depart, arrive, info in self._rides(vertex[2:], t):
                    self._relax(best, previous, heap, (vertex, rides), ('s:' + alight, rides + 1), t, arrive,
                                {'kind': 'ride', 'depart': depart, 'path': info['path'], 'metres': info['metres'], **info})
        if found is None:
            return None
        end, rides, vertex, metres, path = found
        chain = [{'kind': 'walk', 'metres': metres, 'path': path, 'start': end - metres / speed_in, 'end': end}]
        state = (vertex, rides)
        while state is not None:
            prior, edge = previous[state]
            chain.append(edge)
            state = prior
        return list(reversed(chain))

    @staticmethod
    def _relax(best, previous, heap, state, target, start, end, edge):
        if end < best.get(target, math.inf) - 1e-9:
            best[target] = end
            previous[target] = (state, {**edge, 'start': start, 'end': end})
            heapq.heappush(heap, (end, target[1], target[0]))

    # --- results -------------------------------------------------------------------------------
    def _named(self, vertex, fallback):
        if vertex and vertex.startswith('s:') and vertex[2:] in self.stops:
            stop = self.stops[vertex[2:]]
            return {'ref': 'stop:' + stop['id'], 'name': stop['name'], 'x': float(stop['x']), 'y': float(stop['y'])}
        return fallback

    def _option(self, mode, chain, origin, destination):
        legs, current = [], None

        def point_at(p, name=''):
            return {'ref': f'xy:{p[0]:.1f},{p[1]:.1f}', 'name': name or '도로', 'x': round(p[0], 2), 'y': round(p[1], 2)}

        for edge in chain:
            kind = edge['kind']
            path = []
            for p in edge.get('path') or []:
                if not path or math.dist(path[-1], p) > 0.05:
                    path.append(tuple(p))
            if kind == 'ride':
                stops = edge['stops']
                board = self._named('s:' + stops[0], None)
                if current is not None:
                    current['to'] = board
                trip = edge['trip']
                vehicle = {'id': trip['vehicle'], 'name': self.vehicle_names.get(trip['vehicle'], trip['vehicle'])} if trip['vehicle'] else None
                if edge['depart'] - edge['start'] > 0.05:
                    legs.append({'kind': 'wait', 'at': board, 'vehicle': vehicle, 'trip': trip['id'],
                                 'minutes': round(edge['depart'] - edge['start'], 1),
                                 'start': hhmm(edge['start']), 'end': hhmm(edge['depart']), '_t0': edge['start'], '_t1': edge['depart']})
                route = edge['route']
                legs.append({'kind': 'ride', 'route': route['id'], 'route_name': route['name'], 'color': route['color'],
                             'headsign': self.stops[edge['headsign']]['name'] if edge['headsign'] in self.stops else edge['headsign'],
                             'board': board, 'alight': self._named('s:' + stops[-1], None), 'from': board,
                             'to': self._named('s:' + stops[-1], None), 'stops': stops, 'stop_count': len(stops) - 1,
                             'distance_m': edge['metres'], 'minutes': round(edge['end'] - edge['depart'], 1),
                             'start': hhmm(edge['depart']), 'end': hhmm(edge['end']), 'path': path,
                             'vehicle': vehicle, 'trip': trip['id'], 'basis': trip['basis'],
                             'stop_times': [{'stop': t['stop'], 'name': self.stops[t['stop']]['name'] if t['stop'] in self.stops else t['stop'],
                                             'arr': round(t['arr'], 3), 'dep': round(t['dep'], 3)} for t in edge['stop_times']],
                             '_t0': edge['depart'], '_t1': edge['end']})
                current = None
                continue
            if current is not None and current['kind'] == kind:
                current['path'] += [p for p in path if not current['path'] or math.dist(current['path'][-1], p) > 0.05]
                current['distance_m'] += edge['metres']
                current['_t1'] = edge['end']
                continue
            start_point = legs[-1]['to'] if legs and legs[-1].get('to') else (origin if not legs else point_at(path[0] if path else (0, 0)))
            current = {'kind': kind, 'from': start_point, 'to': None, 'distance_m': edge['metres'], 'path': list(path),
                       '_t0': edge['start'], '_t1': edge['end']}
            legs.append(current)
        for i, leg in enumerate(legs):
            if leg['kind'] in ('walk', 'drive') and leg.get('to') is None:
                leg['to'] = destination if i == len(legs) - 1 else point_at(leg['path'][-1])
        legs = [leg for leg in legs if leg['kind'] in ('wait', 'ride') or leg['distance_m'] > 0.5 or len(legs) == 1]
        out_legs, path_xy = [], []
        for leg in legs:
            t0, t1 = leg.pop('_t0'), leg.pop('_t1')
            leg['t0'], leg['t1'] = round(t0, 3), round(t1, 3)   # exact minutes after midnight, for playback
            if leg['kind'] in ('walk', 'drive'):
                leg['minutes'] = round(t1 - t0, 1)
                leg['start'], leg['end'] = hhmm(t0), hhmm(t1)
            if 'path' in leg:
                leg['distance_m'] = round(leg['distance_m'], 1)
                leg['path'] = [[round(x, 2), round(y, 2)] for x, y in leg['path']]
                leg['path_xy'] = [c for p in leg['path'] for c in p]
                path_xy += leg['path_xy'] if not path_xy or path_xy[-2:] != leg['path_xy'][:2] else leg['path_xy'][2:]
            out_legs.append(leg)
        start, end = chain[0]['start'], chain[-1]['end']
        rides = sum(1 for leg in out_legs if leg['kind'] == 'ride')
        return {'mode': mode, 'label': LABELS[mode], 'fastest': False, 'depart': hhmm(start), 'arrive': hhmm(end),
                't0': round(start, 3), 't1': round(end, 3),
                'walk_min': round(sum(l['t1'] - l['t0'] for l in out_legs if l['kind'] == 'walk'), 1),
                'wait_min': round(sum(l['t1'] - l['t0'] for l in out_legs if l['kind'] == 'wait'), 1),
                'ride_min': round(sum(l['t1'] - l['t0'] for l in out_legs if l['kind'] == 'ride'), 1),
                'total_min': round(end - start, 1),
                'distance_m': round(sum(leg.get('distance_m', 0) for leg in out_legs), 1),
                'walk_m': round(sum(leg['distance_m'] for leg in out_legs if leg['kind'] == 'walk'), 1),
                'transfers': max(0, rides - 1), 'legs': out_legs, 'path_xy': path_xy, '_end': end}

    def route(self, origin_ref, destination_ref, mode='all', at=None):
        if mode not in MODES:
            raise RouteError('mode는 all·walk·shuttle·vehicle 중 하나입니다.')
        if origin_ref == destination_ref:
            raise RouteError('출발지와 도착지가 같습니다.')
        start = float(at)
        wanted = ('walk', 'shuttle', 'vehicle') if mode == 'all' else (mode,)
        options, notes = [], []
        origin = destination = None
        for kind in wanted:
            overlay = {}
            origin, sources = self._attach(origin_ref, kind, overlay)
            destination, targets = self._attach(destination_ref, kind, overlay)
            targets = [(vertex, metres, path[::-1]) for vertex, metres, path in targets]   # walked graph → door
            if kind == 'vehicle':
                # Access connectors are walked; between them the car follows the vehicle graph.
                chain = self._search('vehicle', sources, targets, start, False, overlay)
            else:
                chain = self._search('walk', sources, targets, start, kind == 'shuttle', overlay, need_ride=kind == 'shuttle')
            if chain is None:
                notes.append({'walk': '걸어서 갈 수 있는 도로 경로가 없습니다.',
                              'shuttle': '지금 탈 수 있는 셔틀 경로가 없습니다(운행 시간 또는 노선 확인).',
                              'vehicle': '차량이 다닐 수 있는 도로 경로가 없습니다(통행 제한·일방통행 확인).'}[kind])
                continue
            options.append(self._option(kind, chain, origin, destination))
        people = [o for o in options if o['mode'] in ('walk', 'shuttle')]
        if people:
            fastest = min(people, key=lambda o: (o['_end'], o['transfers']))
            fastest['fastest'] = True
            shuttle = next((o for o in people if o['mode'] == 'shuttle'), None)
            walk = next((o for o in people if o['mode'] == 'walk'), None)
            if shuttle and walk and shuttle['_end'] >= walk['_end']:
                notes.append('셔틀을 기다리는 것보다 걸어가는 편이 빠릅니다.')
        options.sort(key=lambda o: (o['mode'] == 'vehicle', o['_end']))
        for option in options:
            option.pop('_end')
        return {'from': origin, 'to': destination, 'at': hhmm(start), 'mode': mode, 'options': options, 'notes': notes}


def network_path(router, from_stop, to_stop):
    """Driving path between two shuttle stops over the vehicle graph (for shuttle leg paths), or None."""
    chain = router._search('vehicle', [('s:' + from_stop, 0.0, [])], [('s:' + to_stop, 0.0, [])], 0.0, False, {})
    if chain is None:
        return None
    points = []
    for edge in chain:
        for p in edge.get('path') or []:
            if not points or math.dist(points[-1], p) > 0.05:
                points.append(tuple(p))
    return points
