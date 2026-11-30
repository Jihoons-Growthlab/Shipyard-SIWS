"""Golden vectors of the shuttle simulation for its ports (portal siws-nav/fleet.js, twin ShuttleSimulation.cs).

    python3 shuttle_sim_vectors.py          # rewrite shared/contracts/fixtures/shuttle_sim_vectors.json

A small fixed network (two routes, three vehicles incl. one under maintenance, one timetable-only route) and the
vehicle states at sample times. test_shuttle_sim.py fails when shuttle_sim.py output drifts from the file; the ports
read the same file in their tests, so all three stay identical.
"""
import json
from pathlib import Path

import shuttle_sim

FIXTURE = Path(__file__).resolve().parents[2] / 'shared/contracts/fixtures/shuttle_sim_vectors.json'
NETWORK = {
    'timezone': 'Asia/Seoul',
    'stops': [{'id': 'S1', 'name': '정문', 'x': 0, 'y': 0}, {'id': 'S2', 'name': '공장', 'x': 600, 'y': 0},
              {'id': 'S3', 'name': '안벽', 'x': 600, 'y': 400}, {'id': 'S4', 'name': '창고', 'x': 0, 'y': 400}],
    'routes': [
        {'id': 'A', 'name': '본선', 'color': '#1568a5', 'first_departure': '07:00', 'last_departure': '08:00', 'headway_min': 10,
         'stops': ['S1', 'S2', 'S3'],
         'legs': [{'from': 'S1', 'to': 'S2', 'run_min': 4, 'length_m': 600, 'path_source': '야드 도로', 'dwell_sec': 60,
                   'path': [[0, 0], [600, 0]]},
                  {'from': 'S2', 'to': 'S3', 'run_min': 3, 'length_m': 400, 'path_source': '야드 도로', 'dwell_sec': None,
                   'path': [[600, 0], [600, 400]]}]},
        {'id': 'B', 'name': '지선', 'color': '#087867', 'first_departure': '07:05', 'last_departure': '07:25', 'headway_min': 20,
         'stops': ['S1', 'S4'],
         'legs': [{'from': 'S1', 'to': 'S4', 'run_min': 5, 'length_m': 400, 'path_source': '야드 도로', 'dwell_sec': None,
                   'path': [[0, 0], [0, 400]]}]},
    ],
    'vehicles': [{'id': 'V1', 'name': '1호', 'route': 'A', 'service_status': '운행'},
                 {'id': 'V2', 'name': '2호', 'route': 'A', 'service_status': '운행'},
                 {'id': 'V9', 'name': '9호', 'route': 'A', 'service_status': '정비'}],
    'plans': [{'vehicle': 'V1', 'route': 'A', 'start_stop': 'S1', 'first_departure': '07:00', 'last_departure': '08:00', 'layover_min': 2, 'data_basis': '가정'},
              {'vehicle': 'V2', 'route': 'A', 'start_stop': 'S3', 'first_departure': '07:10', 'last_departure': '07:40', 'layover_min': None, 'data_basis': '확정'},
              {'vehicle': 'V9', 'route': 'A', 'start_stop': 'S1', 'first_departure': '07:00', 'last_departure': '08:00', 'layover_min': 2, 'data_basis': '가정'}],
}
TIMES = [6 * 60 + 50, 7 * 60, 7 * 60 + 0.3, 7 * 60 + 2, 7 * 60 + 3.9, 7 * 60 + 4.5, 7 * 60 + 6, 7 * 60 + 8.2, 7 * 60 + 9,
         7 * 60 + 12.5, 7 * 60 + 33.3, 8 * 60 + 30]


for _route in NETWORK['routes']:   # the flat twin of each path, as the ERP sends it (Unity reads only flat arrays)
    for _leg in _route['legs']:
        _leg['path_xy'] = [c for p in _leg['path'] for c in p]


def build():
    fleet = shuttle_sim.Fleet(NETWORK)
    rounded = lambda v: round(v, 4) if isinstance(v, float) else v
    return {'network': NETWORK, 'trips': fleet.trips,
            'samples': [{'t': t, 'states': [{k: rounded(v) for k, v in s.items()} for s in fleet.states(t)]} for t in TIMES]}


if __name__ == '__main__':
    FIXTURE.write_text(json.dumps(build(), ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(FIXTURE)
