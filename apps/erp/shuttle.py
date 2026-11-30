"""Yard shuttle bus network: boarding stops, routes with their stop order and timetable, and the shuttle fleet.

Stops sit on yard coordinates (m, same plane as location_geometry). A route visits its stops in stop_seq order and runs
back the same way. Each route stop after the first carries the leg from the previous stop: driving minutes (run_min) and
the via points the bus follows (path, "x,y;x,y", yard m, endpoints excluded). path_source tells whether the leg follows
the registered yard roads or is a straight estimate where no road is registered yet.

GET /api/shuttle_network joins everything for the portal shuttle page and the digital twin (route finding).
"""

import math
import re

VEHICLE_TYPES = ['소형 셔틀', '중형 전기버스', '대형 버스']
SERVICE = ['운행', '대기', '정비']
PATH_SOURCES = ['야드 도로', '직선 추정']
PLAN_BASIS = ['확정', '가정']
CHOICES = {'vehicle_type': VEHICLE_TYPES, 'service_status': SERVICE, 'path_source': PATH_SOURCES, 'data_basis': PLAN_BASIS}
TIMEZONE = 'Asia/Seoul'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS shuttle_stops(id TEXT PRIMARY KEY, name TEXT NOT NULL,
 location TEXT REFERENCES locations(id), x REAL NOT NULL, y REAL NOT NULL);
CREATE TABLE IF NOT EXISTS shuttle_routes(id TEXT PRIMARY KEY, name TEXT NOT NULL, color TEXT NOT NULL,
 first_departure TEXT NOT NULL, last_departure TEXT NOT NULL, headway_min INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS shuttle_route_stops(route TEXT NOT NULL REFERENCES shuttle_routes(id), stop_seq INTEGER NOT NULL,
 stop TEXT NOT NULL REFERENCES shuttle_stops(id), run_min INTEGER, path TEXT, path_source TEXT, dwell_sec REAL,
 PRIMARY KEY(route, stop_seq));
CREATE TABLE IF NOT EXISTS shuttle_vehicle_plans(vehicle TEXT PRIMARY KEY REFERENCES shuttle_vehicles(id),
 route TEXT NOT NULL REFERENCES shuttle_routes(id), start_stop TEXT NOT NULL REFERENCES shuttle_stops(id),
 first_departure TEXT NOT NULL, last_departure TEXT NOT NULL, layover_min INTEGER, data_basis TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS shuttle_vehicles(id TEXT PRIMARY KEY, name TEXT NOT NULL,
 route TEXT REFERENCES shuttle_routes(id), vehicle_type TEXT NOT NULL, seats INTEGER NOT NULL,
 plate_no TEXT NOT NULL, service_status TEXT NOT NULL);
'''
FIELDS = {
    'shuttle_stops': ('id', 'name', 'location', 'x', 'y'),
    'shuttle_routes': ('id', 'name', 'color', 'first_departure', 'last_departure', 'headway_min'),
    'shuttle_route_stops': ('route', 'stop_seq', 'stop', 'run_min', 'path', 'path_source', 'dwell_sec'),
    'shuttle_vehicles': ('id', 'name', 'route', 'vehicle_type', 'seats', 'plate_no', 'service_status'),
    # Operation plan of one vehicle (shuttle_sim.py): it leaves start_stop (a terminal of the route) at first_departure
    # and shuttles between the terminals, turning round for layover_min, while departures fall before last_departure.
    'shuttle_vehicle_plans': ('vehicle', 'route', 'start_stop', 'first_departure', 'last_departure', 'layover_min',
                              'data_basis'),
}
OPTIONAL = {'shuttle_stops': {'location'}, 'shuttle_route_stops': {'run_min', 'path', 'path_source', 'dwell_sec'},
            'shuttle_vehicle_plans': {'layover_min'},
            'shuttle_vehicles': {'route'}}
NUMBERS = {'stop_seq', 'run_min', 'headway_min', 'seats', 'layover_min'}
# dwell_sec may be 0 (pass-through stop): checked in write, kept out of NUMBERS whose minimum is 1.
FLOATS = {'dwell_sec'}
PREFIXES = {}
DATES = set()
READS = set(FIELDS) | {'shuttle_network', 'shuttle_schedule'}
KEYS = {'shuttle_stops': 'id', 'shuttle_routes': 'id', 'shuttle_vehicles': 'id'}
TIME = re.compile(r'([01]\d|2[0-3]):[0-5]\d')
COLOR = re.compile(r'#[0-9a-fA-F]{6}')
YARD_LIMIT = 5000   # m from the yard origin
MAX_POINTS = 60


def parse_path(text):
    """'x,y;x,y' -> [[x, y], ...] (yard m)."""
    points = []
    for item in (text or '').split(';'):
        if not item.strip():
            continue
        x, y = (float(value) for value in item.split(','))
        points.append([x, y])
    return points


def upsert(db, table, v, key):
    updates = ','.join(f'{column}=excluded.{column}' for column in v if column not in key)
    db.execute(f'INSERT INTO {table} ({",".join(v)}) VALUES ({",".join("?" for _ in v)}) '
               f'ON CONFLICT({",".join(key)}) DO UPDATE SET {updates}', tuple(v.values()))


def write(db, action, v, api):
    require, lookup = api.require, api.lookup
    if action == 'shuttle_stops':
        if v['location']:
            lookup(db, 'locations', v['location'])
        require(abs(v['x']) <= YARD_LIMIT and abs(v['y']) <= YARD_LIMIT, f'정류장 좌표는 야드 원점에서 ±{YARD_LIMIT} m 안으로 입력하세요.')
    elif action == 'shuttle_routes':
        require(COLOR.fullmatch(v['color']), '노선 색은 #RRGGBB 형식으로 입력하세요.')
        require(TIME.fullmatch(v['first_departure']) and TIME.fullmatch(v['last_departure']), '첫차·막차는 HH:MM(24시간)으로 입력하세요.')
        require(v['first_departure'] < v['last_departure'], '막차는 첫차보다 늦어야 합니다.')
        require(v['headway_min'] <= 120, '배차간격은 1~120분으로 입력하세요.')
    elif action == 'shuttle_vehicle_plans':
        vehicle = lookup(db, 'shuttle_vehicles', v['vehicle'])
        lookup(db, 'shuttle_routes', v['route'])
        terminals = [r['stop'] for r in db.execute('SELECT stop FROM shuttle_route_stops WHERE route=? ORDER BY stop_seq', (v['route'],))]
        require(terminals and v['start_stop'] in (terminals[0], terminals[-1]), '출발 정류장은 노선의 첫 정류장이나 마지막 정류장이어야 합니다.')
        require(vehicle['route'] in (None, v['route']), '차량에 배정된 노선과 운행 계획 노선이 다릅니다.')
        require(TIME.fullmatch(v['first_departure']) and TIME.fullmatch(v['last_departure']), '첫 출발·마지막 출발은 HH:MM(24시간)으로 입력하세요.')
        require(v['first_departure'] <= v['last_departure'], '마지막 출발은 첫 출발보다 늦어야 합니다.')
        require(v['layover_min'] is None or v['layover_min'] <= 60, '회차 시간은 1~60분으로 입력하세요(비우면 3분 가정).')
        require(v['data_basis'] in PLAN_BASIS, '자료 구분(확정·가정)을 선택하세요.')
        upsert(db, action, v, ('vehicle',))
        return v['vehicle']
    elif action == 'shuttle_vehicles':
        if v['route']:
            lookup(db, 'shuttle_routes', v['route'])
        require(v['vehicle_type'] in VEHICLE_TYPES, '차종을 목록에서 선택하세요.')
        require(v['service_status'] in SERVICE, '운행 상태를 목록에서 선택하세요.')
        require(v['seats'] <= 80, '좌석 수는 1~80으로 입력하세요.')
    else:
        lookup(db, 'shuttle_routes', v['route'])
        lookup(db, 'shuttle_stops', v['stop'])
        require(v['stop_seq'] <= 50, '정류장 순서는 1~50으로 입력하세요.')
        require(v['dwell_sec'] is None or 0 <= v['dwell_sec'] <= 600, '정차 시간은 0~600초로 입력하세요(비우면 30초 가정).')
        if v['stop_seq'] == 1:
            require(v['run_min'] is None and not v['path'], '첫 정류장에는 이전 구간(주행 시간·경로)을 입력하지 않습니다.')
            v['path_source'] = None
        else:
            require(v['run_min'] is not None and v['run_min'] <= 120, '이전 정류장에서 오는 주행 시간을 1~120분으로 입력하세요.')
            require(v['path_source'] in PATH_SOURCES, '경로 출처를 목록에서 선택하세요.')
            try:
                points = parse_path(v['path'])
            except ValueError:
                points = None
            require(points is not None and len(points) <= MAX_POINTS and
                    all(math.isfinite(c) and abs(c) <= YARD_LIMIT for p in points for c in p),
                    f'경유점은 "x,y;x,y" 형식의 야드 좌표(m)로 최대 {MAX_POINTS}개까지 입력하세요.')
            v['path'] = ';'.join(f'{x:g},{y:g}' for x, y in points) or None
        clash = db.execute('SELECT stop_seq FROM shuttle_route_stops WHERE route=? AND stop=? AND stop_seq<>?',
                           (v['route'], v['stop'], v['stop_seq'])).fetchone()
        require(not clash, f'이 노선은 이미 {clash["stop_seq"] if clash else ""}번째로 같은 정류장을 지납니다.')
        upsert(db, action, v, ('route', 'stop_seq'))
        return f'{v["route"]}#{v["stop_seq"]}'
    upsert(db, action, v, (KEYS[action],))
    return v[KEYS[action]]


def network(db):
    """Stops, routes (ordered stops and legs with yard paths) and vehicles in one document."""
    stops = [dict(row) for row in db.execute('''SELECT s.*, l.name AS location_name FROM shuttle_stops s
        LEFT JOIN locations l ON l.id=s.location ORDER BY s.id''')]
    where = {stop['id']: (stop['x'], stop['y']) for stop in stops}
    legs = {}
    for row in db.execute('SELECT * FROM shuttle_route_stops ORDER BY route, stop_seq'):
        legs.setdefault(row['route'], []).append(dict(row))
    routes = []
    for row in db.execute('SELECT * FROM shuttle_routes ORDER BY id'):
        route = dict(row)
        sequence = legs.get(route['id'], [])
        route['stops'] = [item['stop'] for item in sequence]
        route['legs'] = []
        for before, item in zip(sequence, sequence[1:]):
            points = [list(where[before['stop']]), *parse_path(item['path']), list(where[item['stop']])]
            route['legs'].append({
                'from': before['stop'], 'to': item['stop'], 'run_min': item['run_min'],
                'length_m': round(sum(math.dist(a, b) for a, b in zip(points, points[1:])), 1),
                'path': points, 'path_xy': [c for p in points for c in p], 'path_source': item['path_source'],
                'dwell_sec': item.get('dwell_sec')})
        route['run_min'] = sum(leg['run_min'] for leg in route['legs'])
        route['length_m'] = round(sum(leg['length_m'] for leg in route['legs']), 1)
        routes.append(route)
    vehicles = [dict(row) for row in db.execute('SELECT * FROM shuttle_vehicles ORDER BY id')]
    plans = [dict(row) for row in db.execute('SELECT * FROM shuttle_vehicle_plans ORDER BY vehicle')]
    return {'version': 1, 'source': 'erp', 'timezone': TIMEZONE, 'coordinates': 'yard_m',
            'stops': stops, 'routes': routes, 'vehicles': vehicles, 'plans': plans}


def upgrade(db):
    """dwell_sec on a shuttle_route_stops table created before it existed."""
    import storage

    if isinstance(db, storage.Postgres):
        db.execute('ALTER TABLE shuttle_route_stops ADD COLUMN IF NOT EXISTS dwell_sec DOUBLE PRECISION')
    elif 'dwell_sec' not in {row['name'] for row in db.execute('PRAGMA table_info(shuttle_route_stops)')}:
        db.execute('ALTER TABLE shuttle_route_stops ADD COLUMN dwell_sec REAL')


def read(db, table):
    if table == 'shuttle_network':
        return network(db)
    if table == 'shuttle_schedule':
        import shuttle_sim
        return shuttle_sim.schedule(network(db))
    if table == 'shuttle_vehicle_plans':
        return [dict(row) for row in db.execute('SELECT * FROM shuttle_vehicle_plans ORDER BY vehicle')]
    if table == 'shuttle_route_stops':
        return [dict(row) for row in db.execute('SELECT * FROM shuttle_route_stops ORDER BY route, stop_seq')]
    if table in FIELDS:
        return [dict(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY id')]
    return None
