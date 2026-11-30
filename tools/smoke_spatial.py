#!/usr/bin/env python3
"""Integration check of the shared spatial data and route finder through the running Portal (real login, real ERP).

    python3 tools/smoke_spatial.py [--portal http://127.0.0.1:8080] [--closure-check]

Asks for an ERP account on the terminal (or uses SHIPYARD_API_TOKEN), goes through the Portal exactly like the
browser pages (/shuttle/, /twin/) and prints PASS/FAIL per check. The password is sent only to the Portal login and
is not stored or printed. --closure-check temporarily closes one road link (통행 금지) to see the route avoid it and
restores it afterwards; it needs write access to 관리 › 도로망·공간.
"""
import argparse
import getpass
import json
import os
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

RESULTS = []


def check(name, ok, detail=''):
    ok = bool(ok)
    RESULTS.append(ok)
    print(('PASS ' if ok else 'FAIL ') + name + (f' — {detail}' if detail else ''))
    return ok


def call(base, path, token=None, body=None, raw=False):
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.update({'Content-Type': 'application/json', 'Origin': base})
    try:
        with urlopen(Request(base + path, data=data, headers=headers), timeout=20) as response:
            payload = response.read()
            return response.status, payload if raw else json.loads(payload)
    except HTTPError as error:
        payload = error.read()
        try:
            return error.code, json.loads(payload)
        except ValueError:
            return error.code, payload


def gap(point, path):
    """Distance (m) from a point to a polyline."""
    best = float('inf')
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        dx, dy = bx - ax, by - ay
        span = dx * dx + dy * dy
        t = 0.0 if span == 0 else max(0.0, min(1.0, ((point[0] - ax) * dx + (point[1] - ay) * dy) / span))
        best = min(best, ((point[0] - ax - dx * t) ** 2 + (point[1] - ay - dy * t) ** 2) ** 0.5)
    return best


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--portal', default='http://127.0.0.1:8080')
    parser.add_argument('--closure-check', action='store_true')
    args = parser.parse_args()
    base = args.portal.rstrip('/')

    token = os.environ.get('SHIPYARD_API_TOKEN')
    logged_in = False
    if not token:
        user = input('ERP 아이디: ').strip()
        password = getpass.getpass('ERP 비밀번호: ')
        status, body = call(base, '/api/login', body={'id': user, 'password': password})
        if not check('포털 경유 로그인', status == 200 and 'token' in body, f'HTTP {status}'):
            return 1
        token, logged_in = body['token'], True
    try:
        status, me = call(base, '/api/me', token)
        check('세션 확인 /api/me', status == 200, f"{me.get('id')} · {me.get('group_id')}" if status == 200 else f'HTTP {status}')

        status, page = call(base, '/shuttle/', raw=True)
        check('Portal /shuttle/ 길찾기 탭', status == 200 and b'id="tab-find"' in page)
        status, twin = call(base, '/twin/', raw=True)
        check('Portal /twin/ 웹 트윈', status == 200, f'HTTP {status}')

        status, spatial = call(base, '/api/spatial_network', token)
        if not check('GET /api/spatial_network', status == 200 and spatial.get('links'), f'HTTP {status}'):
            return 1
        links, places = spatial['links'], spatial['places']
        check('도로 구간 path_xy와 길이', all(len(l['path_xy']) >= 4 and l['length_m'] > 0 for l in links), f'{len(links)}개 구간')
        stops = [p for p in places if p['kind'] == '정류장']
        check('정류장 모두 도로 연결', all(p['routable'] for p in stops), f'{len(stops)}개 정류장')
        south = [l for l in links if l['data_source'] == '배치 기준 보완']
        check('남측 보완 도로', len(south) > 0, f'{len(south)}개 구간')

        status, shuttle = call(base, '/api/shuttle_network', token)
        legs = [leg for route in shuttle.get('routes', []) for leg in route['legs']] if status == 200 else []
        check('GET /api/shuttle_network 유지', status == 200 and legs, f'{len(legs)}개 구간')
        check('셔틀 구간 모두 도로 경로', all(leg['path_source'] == '야드 도로' for leg in legs))

        status, schedule = call(base, '/api/shuttle_schedule', token)
        trips = schedule.get('trips', []) if status == 200 else []
        check('GET /api/shuttle_schedule 운행 일정', status == 200 and trips, f"{len(trips)}개 편 · 가정: {len(schedule.get('assumptions', [])) if status == 200 else '-'}건")
        status, positions = call(base, '/api/shuttle_positions?at=12:00', token)
        states = {v['vehicle']: v['state'] for v in positions.get('vehicles', [])} if status == 200 else {}
        check('GET /api/shuttle_positions 차량 상태', status == 200 and states, ', '.join(f'{k} {v}' for k, v in sorted(states.items())))
        status, again = call(base, '/api/shuttle_positions?at=12:00', token)
        check('같은 시각 같은 상태(결정적)', status == 200 and again == positions)
        for module in ('motion', 'spatial', 'clock', 'fleet', 'navigation', 'camera'):
            status, _ = call(base, f'/shuttle/nav/{module}.js', raw=True)
            check(f'Portal /shuttle/nav/{module}.js', status == 200, f'HTTP {status}')

        facilities = [p['ref'] for p in places if p['kind'] == '시설' and p['routable']]
        cases = [('stop:MAIN-GATE', 'place:DEMO-A-ST'), (facilities[0], facilities[-1]), ('xy:150,120', 'stop:SOUTH-PIER')]
        for origin, destination in cases:
            status, route = call(base, '/api/route?' + urlencode({'from': origin, 'to': destination, 'at': '09:00'}), token)
            if not check(f'경로 {origin} → {destination}', status == 200 and route.get('options'), f'HTTP {status}' if status != 200 else
                         ', '.join(f"{o['label']} {o['total_min']}분" for o in route['options'])):
                continue
            modes = {o['mode'] for o in route['options']}
            check('  도보·차량 옵션', {'walk', 'vehicle'} <= modes, ', '.join(sorted(modes)))
            rides = [leg for o in route['options'] for leg in o['legs'] if leg['kind'] == 'ride']
            check('  승차 구간에 노선·정류장·차량·정류장 시각', all(leg['route'] and leg['board'] and leg['alight'] and leg.get('stop_times')
                                                         and 't0' in leg for leg in rides), f'{len(rides)}개 승차')
            check('  모든 옵션에 경로 좌표', all(len(o['path_xy']) >= 4 for o in route['options']))

        status, body = call(base, '/api/route?' + urlencode({'from': 'xy:5000,5000', 'to': 'stop:MAIN-GATE'}), token)
        check('도로에서 먼 지점 거부(400)', status == 400, body.get('error', '') if isinstance(body, dict) else '')
        status, _ = call(base, '/api/route?' + urlencode({'from': 'stop:MAIN-GATE', 'to': 'stop:MAIN-PIER', 'at': '25:00'}), token)
        check('잘못된 시각 거부(400)', status == 400)
        status, _ = call(base, '/api/route?' + urlencode({'from': 'stop:MAIN-GATE', 'to': 'stop:MAIN-PIER'}))
        check('토큰 없이 401', status == 401)

        if args.closure_check:
            closure(base, token, spatial)
    finally:
        if logged_in:
            status, _ = call(base, '/api/logout', token, body={})
            check('로그아웃', status in (200, 201))
    print(f'\n{sum(RESULTS)}/{len(RESULTS)} 통과')
    return 0 if all(RESULTS) else 1


def closure(base, token, spatial):
    """Close a road link the vehicle route uses for a moment and check that the route avoids it; always restore."""
    query = '/api/route?' + urlencode({'from': 'stop:MAIN-GATE', 'to': 'stop:MAIN-ASSY', 'mode': 'vehicle'})
    status, route = call(base, query, token)
    if status != 200 or not route['options']:
        return check('통행 금지 점검 준비', False, f'HTTP {status}')
    drive = next(leg['path'] for leg in route['options'][0]['legs'] if leg['kind'] == 'drive')
    middle = lambda l: [(l['path'][0][0] + l['path'][-1][0]) / 2, (l['path'][0][1] + l['path'][-1][1]) / 2]
    used = [l for l in spatial['links'] if l['length_m'] > 20 and gap(middle(l), drive) < 1.0]
    if not check('통행 금지 점검 구간 선택', used, f'경로 위 구간 {len(used)}개'):
        return
    link = max(used, key=lambda l: l['length_m'])
    row = {k: link[k] for k in ('id', 'from_node', 'to_node', 'name', 'width_m', 'access', 'direction', 'speed_kmh',
                                'link_kind', 'data_source')}
    row['name'] = row['name'] or ''
    row['path'] = ';'.join(f'{x:g},{y:g}' for x, y in link['path'][1:-1])
    status, body = call(base, '/api/road_links', token, body={**row, 'access': '통행 금지'})
    if not check(f'구간 {link["id"]} 통행 금지 등록', status in (200, 201), body.get('error', '') if isinstance(body, dict) else ''):
        return
    try:
        status, closed = call(base, query, token)
        options = closed.get('options') if status == 200 else None
        if options:
            path = [p for leg in options[0]['legs'] if leg['kind'] == 'drive' for p in leg['path']]
            check('통행 금지 구간 회피', gap(middle(link), path) > 2.0,
                  f"{route['options'][0]['distance_m']} m → {options[0]['distance_m']} m")
        else:
            check('통행 금지 구간 회피', status == 200, '우회 경로 없음(정상일 수 있음)')
    finally:
        status, _ = call(base, '/api/road_links', token, body=row)
        check(f'구간 {link["id"]} 원래대로 복구', status in (200, 201))


if __name__ == '__main__':
    sys.exit(main())
