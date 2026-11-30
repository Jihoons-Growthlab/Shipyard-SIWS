"""Move the twin's road plan into the ERP road network and tie facilities and shuttle stops to it.

1. Road centre lines of the twin scenery (scenery.json `roads`) are cut at their crossings and T-junctions into
   road_nodes/road_links (data_source 트윈 도로, bridges kept).
2. The south production lines (FLEET·DEMO-A·DEMO-B) had no roads past the south access point. SOUTH_ROADS lays the
   missing ones in the gaps between the facilities (data_source 배치 기준 보완: from the facility layout, to be
   confirmed on site); the script refuses any that overlaps a facility other than a pier root.
3. Every facility with a footprint gets an access connector from the point of its outline nearest a road to a node on
   that road (≤ 120 m); every shuttle stop gets one from its boarding point.
4. Shuttle leg paths (shuttle_route_stops.path) are recomputed as driving paths over the network (routing.py).

The road network is meant to be edited in the ERP afterwards, so the script stops when one exists; --replace deletes
road_access, road_links and road_nodes and builds them again. docs/spatial-routing.md describes the model.
"""
import argparse
import json
import math
import os
from contextlib import closing
from pathlib import Path

import app
import routing
import spatial
import storage

SCENERY = Path(__file__).resolve().parents[1] / 'twin/unity/Assets/ShipyardTwin/Runtime/Resources/ShipyardTwin/scenery.json'
# South production lines, local axes: u along the coast (22°), v landward (112°), origin at the end of the south
# access road (917.02, 559.84). Shoreline (dock gates) v = -77.5; workshop rows v 20..65 and 75..120; dock heads
# v 102.5, PE yards from v 112.5; storages v -60..-15; piers from v -67.5 seaward.
SOUTH_ORIGIN = (917.02, 559.84)
SOUTH_HEADING = 22.0
SOUTH_ROADS = (   # (name, (u0, v0), (u1, v1), width m)
    ('남측 진입로 연장', (0, 0), (44.5, 0), 10),
    ('4도크 서측 도로', (44.5, 0), (44.5, 135), 7),
    ('도크 헤드 도로', (44.5, 107.5), (170, 107.5), 8),
    ('5도크 동측 도로', (170, 107.5), (170, -63.75), 10),
    ('의장 안벽 전면 도로', (170, -63.75), (590, -63.75), 7),   # between pier roots (-67.5) and storages (-60)
    ('조립장 사이 도로', (-180, 70), (44.5, 70), 7),
    ('선행의장장 후면 도로', (-180, 135), (44.5, 135), 7),
)
# Stops that stood off the roads (inside a PE yard, on a pier root) move to the nearest road point serving them.
STOP_MOVES = {'SOUTH-DOCK': (105, 107.5), 'SOUTH-PIER': (322.5, -63.75)}
SPEED_KMH, BRIDGE_SPEED_KMH = 20, 15
MERGE_M = 3.0


def south(u, v):
    a = math.radians(SOUTH_HEADING)
    along, land = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    return (round(SOUTH_ORIGIN[0] + u * along[0] + v * land[0], 2), round(SOUTH_ORIGIN[1] + u * along[1] + v * land[1], 2))


def rectangle(a, b, half):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy)
    ux, uy = dx / n, dy / n
    px, py = -uy * half, ux * half
    return [(a[0] - ux * half + px, a[1] - uy * half + py), (b[0] + ux * half + px, b[1] + uy * half + py),
            (b[0] + ux * half - px, b[1] + uy * half - py), (a[0] - ux * half - px, a[1] - uy * half - py)]


def footprint(f, grow=0.0):
    a = math.radians(f['heading_deg'])
    c, s = math.cos(a), math.sin(a)
    hx, hy = f['size_x_m'] / 2 + grow, f['size_y_m'] / 2 + grow
    return [(f['x'] + u * hx * c - v * hy * s, f['y'] + u * hx * s + v * hy * c) for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def overlap(p, q):
    """Separating-axis test of two convex polygons; returns the smallest penetration depth (0 when apart)."""
    depth = math.inf
    for poly in (p, q):
        for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
            nx, ny = y0 - y1, x1 - x0
            n = math.hypot(nx, ny)
            nx, ny = nx / n, ny / n
            a = [x * nx + y * ny for x, y in p]
            b = [x * nx + y * ny for x, y in q]
            depth = min(depth, min(max(a), max(b)) - max(min(a), min(b)))
            if depth <= 0:
                return 0.0
    return depth


def project(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    span = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / span)) if span else 0.0
    return t, (a[0] + dx * t, a[1] + dy * t)


def crossing(p, q):
    (x1, y1), (x2, y2) = p
    (x3, y3), (x4, y4) = q
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    slack = 0.02
    if -slack <= t <= 1 + slack and -slack <= u <= 1 + slack:
        t = max(0.0, min(1.0, t))
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def plan(scenery, facilities, stops):
    """Pure: road segments, facilities and stops -> nodes, links, access rows, moved stops, warnings."""
    warnings = []
    segments = []
    for road in scenery['roads']:
        a, b = (road['x0'], road['y0']), (road['x1'], road['y1'])
        if math.dist(a, b) >= 0.5:
            segments.append({'a': a, 'b': b, 'width': road['width'], 'bridge': bool(road.get('bridge')),
                             'source': '트윈 도로', 'name': ''})
    land = [f for f in facilities if f['size_x_m'] > 0 and f['size_y_m'] > 0]
    for name, p0, p1, width in SOUTH_ROADS:
        a, b = south(*p0), south(*p1)
        road = rectangle(a, b, width / 2)
        for f in land:
            depth = overlap(road, footprint(f))
            if depth > 0.01 and f['kind'] != '안벽':
                raise SystemExit(f'보완 도로 "{name}"이(가) 시설 {f["location"]}과 {depth:.1f} m 겹칩니다.')
            if depth > 0.01:
                warnings.append(f'보완 도로 "{name}"은(는) 안벽 {f["location"]} 뿌리부와 {depth:.1f} m 겹칩니다(안벽 진입부).')
        segments.append({'a': a, 'b': b, 'width': width, 'bridge': False, 'source': '배치 기준 보완', 'name': name})

    stops = [dict(s) for s in stops]
    for stop in stops:
        if stop['id'] in STOP_MOVES:
            stop['x'], stop['y'] = south(*STOP_MOVES[stop['id']])

    def nearest(p, skip_bridge=True):
        best = None
        for i, seg in enumerate(segments):
            if skip_bridge and seg['bridge']:
                continue
            t, q = project(p, seg['a'], seg['b'])
            d = math.dist(p, q)
            if best is None or d < best[0]:
                best = (d, i, q)
        return best

    cuts = [[0.0, 1.0] for _ in segments]
    for i, s in enumerate(segments):
        for j in range(i + 1, len(segments)):
            p = crossing((s['a'], s['b']), (segments[j]['a'], segments[j]['b']))
            if p:
                cuts[i].append(project(p, s['a'], s['b'])[0])
                cuts[j].append(project(p, segments[j]['a'], segments[j]['b'])[0])
    attachments = []   # (target_type, target, entrance, segment index, road point)
    for stop in stops:
        d, i, q = nearest((stop['x'], stop['y']))
        if d > spatial.MAX_ACCESS_M:
            warnings.append(f'정류장 {stop["id"]}은(는) 도로에서 {d:.0f} m 떨어져 연결하지 않았습니다.')
            continue
        attachments.append(('정류장', stop['id'], (stop['x'], stop['y']), i, q))
    for f in land:
        corners = footprint(f)
        best = None
        for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1]):
            steps = max(1, int(math.dist((x0, y0), (x1, y1))))
            for k in range(steps + 1):
                p = (x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps)
                hit = nearest(p)
                if hit and (best is None or hit[0] < best[0]):
                    best = (hit[0], p, hit[1], hit[2])
        if best is None or best[0] > spatial.MAX_ACCESS_M:
            warnings.append(f'시설 {f["location"]}은(는) {spatial.MAX_ACCESS_M:.0f} m 안에 도로가 없어 연결하지 않았습니다.')
            continue
        attachments.append(('시설', f['location'], best[1], best[2], best[3]))
    for _, _, _, i, q in attachments:
        cuts[i].append(project(q, segments[i]['a'], segments[i]['b'])[0])

    points = []   # node coordinates; nearby cut points merge into one node

    def node(p):
        for k, q in enumerate(points):
            if math.dist(p, q) < MERGE_M:
                return k
        points.append((round(p[0], 2), round(p[1], 2)))
        return len(points) - 1

    # Crossings and segment ends first, so attachments snap onto junctions rather than the other way round.
    for i, s in enumerate(segments):
        for t in (0.0, 1.0):
            node((s['a'][0] + (s['b'][0] - s['a'][0]) * t, s['a'][1] + (s['b'][1] - s['a'][1]) * t))
    pieces = []
    for i, s in enumerate(segments):
        ids = []
        for t in sorted(set(round(t, 6) for t in cuts[i])):
            k = node((s['a'][0] + (s['b'][0] - s['a'][0]) * t, s['a'][1] + (s['b'][1] - s['a'][1]) * t))
            if not ids or ids[-1] != k:
                ids.append(k)
        for k0, k1 in zip(ids, ids[1:]):
            if math.dist(points[k0], points[k1]) >= 1.0:
                pieces.append((k0, k1, s))
    order = sorted(range(len(points)), key=lambda k: (points[k][0], points[k][1]))
    ids = {k: f'RN-{n + 1:03d}' for n, k in enumerate(order)}
    degree = {}
    seen = set()
    links = []
    for k0, k1, s in pieces:
        key = tuple(sorted((k0, k1)))
        if key in seen:
            continue
        seen.add(key)
        degree[k0] = degree.get(k0, 0) + 1
        degree[k1] = degree.get(k1, 0) + 1
        links.append({'from_node': ids[k0], 'to_node': ids[k1], 'name': s['name'] or None, 'width_m': s['width'],
                      'access': '전체', 'direction': '양방향',
                      'speed_kmh': BRIDGE_SPEED_KMH if s['bridge'] else SPEED_KMH,
                      'link_kind': '교량' if s['bridge'] else '일반 도로', 'data_source': s['source'], 'path': None})
    links.sort(key=lambda l: (l['from_node'], l['to_node']))
    for n, link in enumerate(links):
        link['id'] = f'RL-{n + 1:03d}'
    stop_names = {s['id']: s['name'] for s in stops}
    named = {}
    access = []
    for n, (kind, target, entrance, i, q) in enumerate(sorted(attachments, key=lambda a: (a[0], a[1]))):
        k = node(q)
        if kind == '정류장':
            named.setdefault(k, stop_names[target] + ' 정류장 앞')
        access.append({'id': f'RA-{n + 1:03d}', 'target_type': kind, 'target': target, 'node': ids[k],
                       'x': round(entrance[0], 2), 'y': round(entrance[1], 2)})
    nodes = [{'id': ids[k], 'name': named.get(k), 'x': points[k][0], 'y': points[k][1],
              'node_kind': '끝점' if degree.get(k, 0) <= 1 else '교차로' if degree[k] >= 3 else '경유점'}
             for k in order if k in degree]
    return nodes, links, access, stops, warnings


def simplify(points):
    out = [points[0]]
    for i in range(1, len(points) - 1):
        a, b, c = out[-1], points[i], points[i + 1]
        if math.dist(a, b) < 0.05:
            continue
        if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) > 1e-3 * max(1.0, math.dist(a, c)):
            out.append(b)
    out.append(points[-1])
    return out


def seed(db, scenery, replace=False):
    storage.init_schema(db, app.SCHEMA)
    if db.execute('SELECT 1 FROM road_nodes LIMIT 1').fetchone():
        if not replace:
            raise SystemExit('도로망이 이미 있습니다. ERP에서 편집한 내용을 지우고 다시 만들려면 --replace를 쓰세요.')
        for table in ('road_access', 'road_links', 'road_nodes'):
            db.execute(f'DELETE FROM {table}')
    facilities = [dict(r) for r in db.execute('''SELECT g.*, l.kind FROM location_geometry g JOIN locations l ON l.id=g.location
        ORDER BY g.location''')]
    stops = [dict(r) for r in db.execute('SELECT * FROM shuttle_stops ORDER BY id')]
    nodes, links, access, moved, warnings = plan(scenery, facilities, stops)
    for stop in moved:
        app.write(db, 'shuttle_stops', {k: stop[k] for k in ('id', 'name', 'location', 'x', 'y')})
    for row in nodes:
        app.write(db, 'road_nodes', row)
    for row in links:
        app.write(db, 'road_links', row)
    for row in access:
        app.write(db, 'road_access', row)
    # Shuttle legs follow the road network now.
    import shuttle
    router = routing.Router(spatial.network(db), shuttle.network(db))
    legs = db.execute('SELECT * FROM shuttle_route_stops ORDER BY route, stop_seq').fetchall()
    previous = {}
    for leg in legs:
        leg = dict(leg)
        before = previous.get(leg['route'])
        previous[leg['route']] = leg['stop']
        if leg['stop_seq'] == 1 or before is None:
            continue
        points = routing.network_path(router, before, leg['stop'])
        if points is None:
            warnings.append(f'셔틀 {leg["route"]} {before}→{leg["stop"]} 구간이 도로로 이어지지 않아 직선 추정으로 둡니다.')
            app.write(db, 'shuttle_route_stops', {**leg, 'path': '', 'path_source': '직선 추정'})
            continue
        via = simplify(points)[1:-1]
        app.write(db, 'shuttle_route_stops', {**leg, 'path': ';'.join(f'{x:g},{y:g}' for x, y in via),
                                              'path_source': '야드 도로'})
    return {'nodes': len(nodes), 'links': len(links), 'access': len(access), 'warnings': warnings}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--scenery', default=str(SCENERY))
    parser.add_argument('--replace', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    app.DATABASE_URL = os.environ.get('SHIPYARD_DATABASE_URL')
    if not app.DATABASE_URL:
        parser.error('SHIPYARD_DATABASE_URL을 설정하거나 shipyard-postgres로 실행하세요.')
    scenery = json.loads(Path(args.scenery).read_text(encoding='utf-8'))
    with closing(app.connect()) as db:
        result = seed(db, scenery, args.replace)
        if args.dry_run:
            db.connection.rollback()
        else:
            db.connection.commit()
    if not args.dry_run:
        app.bump_external_cache()
    print(('검증: ' if args.dry_run else '반영: ') + f'노드 {result["nodes"]}, 구간 {result["links"]}, 출입 연결 {result["access"]}')
    for line in result['warnings']:
        print('  - ' + line)


if __name__ == '__main__':
    main()
