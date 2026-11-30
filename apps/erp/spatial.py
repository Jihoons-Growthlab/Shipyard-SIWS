"""Shared yard spatial data: road network (nodes, links with access rules and one-way direction) and the access
connectors that tie facilities and shuttle stops to it. Source of truth for the portal map, the digital twin and the
route finder (routing.py). Coordinates are ERP yard metres (location_geometry); see docs/spatial-routing.md.
"""

import math
import re

import routing

NODE_KINDS = ['교차로', '끝점', '경유점']
ACCESS = list(routing.ACCESS_MODES)
DIRECTIONS = ['양방향', '정방향', '역방향']
LINK_KINDS = ['일반 도로', '교량']
SOURCES = ['트윈 도로', '배치 기준 보완', '현장 확인']
TARGET_TYPES = ['시설', '정류장']
CHOICES = {'node_kind': NODE_KINDS, 'access': ACCESS, 'direction': DIRECTIONS, 'link_kind': LINK_KINDS,
           'data_source': SOURCES, 'target_type': TARGET_TYPES}
SCHEMA = '''
CREATE TABLE IF NOT EXISTS road_nodes(id TEXT PRIMARY KEY, name TEXT, x REAL NOT NULL, y REAL NOT NULL,
 node_kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS road_links(id TEXT PRIMARY KEY, from_node TEXT NOT NULL REFERENCES road_nodes(id),
 to_node TEXT NOT NULL REFERENCES road_nodes(id), name TEXT, width_m REAL NOT NULL, access TEXT NOT NULL,
 direction TEXT NOT NULL, speed_kmh INTEGER NOT NULL, link_kind TEXT NOT NULL, data_source TEXT NOT NULL, path TEXT);
CREATE TABLE IF NOT EXISTS road_access(id TEXT PRIMARY KEY, target_type TEXT NOT NULL, target TEXT NOT NULL,
 node TEXT NOT NULL REFERENCES road_nodes(id), x REAL NOT NULL, y REAL NOT NULL);
'''
FIELDS = {
    'road_nodes': ('id', 'name', 'x', 'y', 'node_kind'),
    'road_links': ('id', 'from_node', 'to_node', 'name', 'width_m', 'access', 'direction', 'speed_kmh', 'link_kind',
                   'data_source', 'path'),
    'road_access': ('id', 'target_type', 'target', 'node', 'x', 'y'),
    'road_node_remove': ('id',),
    'road_link_remove': ('id',),
    'road_access_remove': ('id',),
}
OPTIONAL = {'road_nodes': {'name'}, 'road_links': {'name', 'path'}}
NUMBERS = {'width_m', 'speed_kmh'}
MEASURES = {'width_m'}
PREFIXES = {}
DATES = set()
READS = {'road_nodes', 'road_links', 'road_access', 'spatial_network'}
REMOVALS = {'road_node_remove': 'road_nodes', 'road_link_remove': 'road_links', 'road_access_remove': 'road_access'}
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
YARD_LIMIT = 5000
MAX_ACCESS_M = 120.0
MAX_POINTS = 60


def parse_path(text):
    points = []
    for item in (text or '').split(';'):
        if item.strip():
            x, y = (float(v) for v in item.split(','))
            points.append([x, y])
    return points


def upsert(db, table, v):
    updates = ','.join(f'{c}=excluded.{c}' for c in v if c != 'id')
    db.execute(f'INSERT INTO {table} ({",".join(v)}) VALUES ({",".join("?" for _ in v)}) '
               f'ON CONFLICT(id) DO UPDATE SET {updates}', tuple(v.values()))
    return v['id']


def node_xy(db, key, require):
    row = db.execute('SELECT x, y FROM road_nodes WHERE id=?', (key,)).fetchone()
    require(row, f'도로 노드 {key}을(를) 찾을 수 없습니다.')
    return row['x'], row['y']


def write(db, action, v, api):
    require = api.require
    if action in REMOVALS:
        table = REMOVALS[action]
        require(db.execute(f'SELECT 1 FROM {table} WHERE id=?', (v['id'],)).fetchone(), f'{v["id"]}을(를) 찾을 수 없습니다.')
        if table == 'road_nodes':
            used = db.execute('SELECT id FROM road_links WHERE from_node=? OR to_node=? LIMIT 1', (v['id'], v['id'])).fetchone() or \
                db.execute('SELECT id FROM road_access WHERE node=? LIMIT 1', (v['id'],)).fetchone()
            require(not used, f'노드에 연결된 {used["id"] if used else ""}을(를) 먼저 삭제하거나 다른 노드로 옮기세요.')
        db.execute(f'DELETE FROM {table} WHERE id=?', (v['id'],))
        return v['id']
    require(ID.fullmatch(v['id'] or ''), 'ID는 영문·숫자·._- 조합 64자 이내로 입력하세요.')
    if action == 'road_nodes':
        require(v['node_kind'] in NODE_KINDS, '노드 종류를 목록에서 선택하세요.')
        require(abs(v['x']) <= YARD_LIMIT and abs(v['y']) <= YARD_LIMIT, f'좌표는 야드 원점에서 ±{YARD_LIMIT} m 안으로 입력하세요.')
        return upsert(db, action, v)
    if action == 'road_links':
        require(v['from_node'] != v['to_node'], '시작 노드와 끝 노드가 같습니다.')
        a, b = node_xy(db, v['from_node'], require), node_xy(db, v['to_node'], require)
        require(v['access'] in ACCESS, '통행 제한을 목록에서 선택하세요.')
        require(v['direction'] in DIRECTIONS, '통행 방향을 목록에서 선택하세요.')
        require(v['link_kind'] in LINK_KINDS, '구간 종류를 목록에서 선택하세요.')
        require(v['data_source'] in SOURCES, '자료 출처를 목록에서 선택하세요.')
        require(2 <= v['width_m'] <= 60, '도로 폭은 2~60 m로 입력하세요.')
        require(v['speed_kmh'] <= 80, '제한 속도는 1~80 km/h로 입력하세요.')
        try:
            via = parse_path(v['path'])
        except ValueError:
            via = None
        require(via is not None and len(via) <= MAX_POINTS and all(abs(c) <= YARD_LIMIT for p in via for c in p),
                f'경유점은 "x,y;x,y" 형식의 야드 좌표(m)로 최대 {MAX_POINTS}개까지 입력하세요.')
        v['path'] = ';'.join(f'{x:g},{y:g}' for x, y in via) or None
        require(routing.length([a, *via, b]) >= 1, '구간 길이가 1 m보다 짧습니다.')
        return upsert(db, action, v)
    # road_access
    require(v['target_type'] in TARGET_TYPES, '연결 대상 종류를 목록에서 선택하세요.')
    table = 'locations' if v['target_type'] == '시설' else 'shuttle_stops'
    require(db.execute(f'SELECT 1 FROM {table} WHERE id=?', (v['target'],)).fetchone(),
            f'{v["target_type"]} {v["target"]}을(를) 찾을 수 없습니다.')
    nx, ny = node_xy(db, v['node'], require)
    require(math.dist((nx, ny), (v['x'], v['y'])) <= MAX_ACCESS_M,
            f'출입 지점과 도로 노드 사이는 {MAX_ACCESS_M:.0f} m 이하여야 합니다.')
    return upsert(db, action, v)


def link_rows(db):
    nodes = {r['id']: (r['x'], r['y']) for r in db.execute('SELECT id, x, y FROM road_nodes')}
    rows = []
    for row in db.execute('SELECT * FROM road_links ORDER BY id'):
        item = dict(row)
        points = [list(nodes[item['from_node']]), *parse_path(item['path']), list(nodes[item['to_node']])]
        item['path'] = points
        item['path_xy'] = [c for p in points for c in p]
        item['length_m'] = round(routing.length(points), 1)
        rows.append(item)
    return rows


def access_rows(db):
    return [{**dict(r), 'length_m': round(math.dist((r['x'], r['y']), (r['nx'], r['ny'])), 1)} for r in db.execute(
        'SELECT a.*, n.x AS nx, n.y AS ny FROM road_access a JOIN road_nodes n ON n.id=a.node ORDER BY a.id')]


def network(db):
    access = access_rows(db)
    linked = {(row['target_type'], row['target']) for row in access}
    site = db.execute('SELECT * FROM yard_sites ORDER BY id LIMIT 1').fetchone()
    places = []
    for row in db.execute('''SELECT g.location, g.x, g.y, l.name, l.kind FROM location_geometry g
            JOIN locations l ON l.id=g.location ORDER BY g.location'''):
        places.append({'ref': 'place:' + row['location'], 'kind': '시설', 'id': row['location'], 'name': row['name'],
                       'category': row['kind'], 'x': row['x'], 'y': row['y'], 'routable': ('시설', row['location']) in linked})
    for row in db.execute('SELECT * FROM shuttle_stops ORDER BY id'):
        places.append({'ref': 'stop:' + row['id'], 'kind': '정류장', 'id': row['id'], 'name': row['name'],
                       'category': '셔틀 정류장', 'x': row['x'], 'y': row['y'], 'routable': ('정류장', row['id']) in linked})
    for item in access:
        item.pop('nx'), item.pop('ny')
    return {'version': 1,
            'coordinates': {'frame': 'yard', 'unit': 'm', 'site': dict(site) if site else None, 'unity': '(x, 12, y)'},
            'walk_m_per_min': routing.WALK_M_PER_MIN,
            'nodes': [dict(r) for r in db.execute('SELECT * FROM road_nodes ORDER BY id')],
            'links': link_rows(db), 'access': access, 'places': places}


def read(db, table):
    if table == 'spatial_network':
        return network(db)
    if table == 'road_links':
        return [{k: v for k, v in row.items() if k not in ('path', 'path_xy')} | {'path': ';'.join(
            f'{x:g},{y:g}' for x, y in row['path'][1:-1]) or None} for row in link_rows(db)]
    if table == 'road_access':
        return [{k: v for k, v in row.items() if k not in ('nx', 'ny')} for row in access_rows(db)]
    if table == 'road_nodes':
        return [dict(r) for r in db.execute('SELECT * FROM road_nodes ORDER BY id')]
    return None
