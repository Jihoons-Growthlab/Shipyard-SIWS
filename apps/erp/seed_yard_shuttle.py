"""Register the demo yard shuttle network (stops, routes, timetable, leg paths, fleet) through the ERP write rules.

Stops are boarding points on yard coordinates (m). Leg paths follow the yard roads of the twin scenery
(apps/twin/pipeline/generate_scenery.py, scenery.json `roads`) where they exist; the south yard roads past the
south access point (917.02, 559.84) are not registered yet, so those legs end with a straight estimate.
Running it again only adds missing rows (--reset restores the demo values).
"""
import argparse
import os
from contextlib import closing

import app
import shuttle
import shuttle_sim
import storage

# id, name, facility (locations.id) or None, x, y
STOPS = (
    ('MAIN-GATE', '본 야드 정문', None, -171, -150),
    ('MAIN-ASSY', '블록 조립 1공장', 'GY-ASSY1', 137.5, 300),
    ('MAIN-DOCK', '1도크 업무동', 'DT-DOCK', 137.5, 170),
    ('MAIN-PIER', 'J안벽', 'GY-PIER', 935, -150),
    ('SOUTH-GATE', '남측 야드 입구', None, 792.16, 509.39),
    ('SOUTH-DOCK', '4·5도크', 'FLEET-DK', 971.56, 719.99),
    ('SOUTH-PIER', '남측 의장 안벽', 'FLEET-Q', 1240, 610),
)
ROAD, STRAIGHT = '야드 도로', '직선 추정'
# id, name, colour, first, last, headway (min), [(stop, run_min from the previous stop, via points, path source)]
ROUTES = (
    ('A', '본 야드 구간', '#1568a5', '06:30', '21:30', 10, [
        ('MAIN-GATE', None, '', None),
        ('MAIN-ASSY', 4, '-62,-150;-62,245;137.5,245', ROAD),
        ('MAIN-DOCK', 5, '', ROAD),
        ('MAIN-PIER', 8, '137.5,-78;575,-78;575,-150', ROAD),
    ]),
    ('B', '남측 야드 연결', '#087867', '06:40', '21:40', 15, [
        ('MAIN-GATE', None, '', None),
        ('MAIN-DOCK', 7, '-62,-150;-62,132.5;137.5,132.5', ROAD),
        ('SOUTH-GATE', 8, '137.5,255;590,255;590,266;750.13,492.41', ROAD),
        ('SOUTH-DOCK', 4, '917.02,559.84', STRAIGHT),
        ('SOUTH-PIER', 5, '', STRAIGHT),
    ]),
)
# id, name, route or None, type, seats, plate, status
VEHICLES = (
    ('SB-01', '셔틀 1호', 'A', '중형 전기버스', 25, '경남70바1201', '운행'),
    ('SB-02', '셔틀 2호', 'A', '중형 전기버스', 25, '경남70바1202', '운행'),
    ('SB-03', '셔틀 3호', 'B', '대형 버스', 45, '경남70바1203', '운행'),
    ('SB-04', '셔틀 4호', 'B', '중형 전기버스', 25, '경남70바1204', '운행'),
    ('SB-05', '셔틀 5호', None, '소형 셔틀', 15, '경남70바1205', '정비'),
)


LAYOVER_MIN = 3   # assumed turnaround at a terminal


NIGHT_LAST = '23:30'   # night-shift vehicle: last departure of the day (assumed)


def plans(network):
    """Assumed operation plans (data_basis 가정): the running vehicles of a route leave its first stop one after the
    other, spaced by round trip ÷ vehicles, so each terminal sees an even interval. The first vehicle of a route also
    covers the night shift (00:00–23:30, one vehicle per route): it starts whole round trips before the route's first
    departure so the daytime spacing stays even."""
    rows = []
    for route in network['routes']:
        running = sorted(v['id'] for v in network['vehicles'] if v['route'] == route['id'] and v['service_status'] == '운행')
        if not running:
            continue
        one_way = route['run_min'] + sum(shuttle_sim.dwell_minutes(leg) for leg in route['legs'][:-1])
        cycle = 2 * (one_way + LAYOVER_MIN)
        first = shuttle_sim.clock(route['first_departure'])
        for k, vehicle in enumerate(running):
            start = first + round(k * cycle / len(running))
            night = k == 0
            if night:
                start -= int(first // cycle) * cycle
            rows.append({'vehicle': vehicle, 'route': route['id'], 'start_stop': route['stops'][0],
                         'first_departure': shuttle_sim.hhmm(start),
                         'last_departure': NIGHT_LAST if night else route['last_departure'],
                         'layover_min': LAYOVER_MIN, 'data_basis': '가정'})
    return rows


def seed(db, reset=False):
    """Adds the demo rows that are missing. Rows already in the ERP (edited there, or moved onto the road network by
    seed_spatial.py) are kept; reset=True writes the demo stops, routes and stop orders over them again."""
    storage.init_schema(db, app.SCHEMA)   # shuttle tables on a database created before they existed
    shuttle.upgrade(db)
    has = lambda table, key, value: db.execute(f'SELECT 1 FROM {table} WHERE {key}=?', (value,)).fetchone()
    for key, name, location, x, y in STOPS:
        if location and not has('locations', 'id', location):
            location = None   # the facility is not registered in this database: keep the stop, drop the link
        if reset or not has('shuttle_stops', 'id', key):
            app.write(db, 'shuttle_stops', {'id': key, 'name': name, 'location': location, 'x': x, 'y': y})
    for key, name, color, first, last, headway, stops in ROUTES:
        if reset or not has('shuttle_routes', 'id', key):
            app.write(db, 'shuttle_routes', {'id': key, 'name': name, 'color': color, 'first_departure': first,
                                             'last_departure': last, 'headway_min': headway})
        if reset or not has('shuttle_route_stops', 'route', key):
            db.execute('DELETE FROM shuttle_route_stops WHERE route=?', (key,))
            for seq, (stop, run, path, source) in enumerate(stops, 1):
                app.write(db, 'shuttle_route_stops', {'route': key, 'stop_seq': seq, 'stop': stop, 'run_min': run,
                                                      'path': path, 'path_source': source})
    for key, name, route, kind, seats, plate, status in VEHICLES:
        if reset or not has('shuttle_vehicles', 'id', key):
            app.write(db, 'shuttle_vehicles', {'id': key, 'name': name, 'route': route, 'vehicle_type': kind,
                                               'seats': seats, 'plate_no': plate, 'service_status': status})
    existing = {row['vehicle'] for row in db.execute('SELECT vehicle FROM shuttle_vehicle_plans')}
    for row in plans(shuttle.network(db)):
        if row['vehicle'] not in existing:   # keep plans edited in the ERP
            app.write(db, 'shuttle_vehicle_plans', row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--reset', action='store_true', help='시연 정류장·노선·정류장 순서를 처음 값으로 되돌림(이후 seed_spatial.py --replace 필요)')
    args = parser.parse_args()
    app.DATABASE_URL = os.environ.get('SHIPYARD_DATABASE_URL')
    if not app.DATABASE_URL:
        parser.error('SHIPYARD_DATABASE_URL을 설정하거나 shipyard-postgres로 실행하세요.')
    with closing(app.connect()) as db:
        seed(db, args.reset)
        if args.dry_run:
            db.connection.rollback()
        else:
            db.connection.commit()
    if not args.dry_run:
        app.bump_external_cache()
    print(('검증: ' if args.dry_run else '반영: ') +
          f'정류장 {len(STOPS)}, 노선 {len(ROUTES)}, 차량 {len(VEHICLES)}')


if __name__ == '__main__':
    main()
