import json
import unittest
from contextlib import closing

import app
import routing
import seed_spatial
import seed_yard_shuttle
import shuttle_sim
import shuttle_sim_vectors
import test_app


class ShuttleSimTest(unittest.TestCase):
    def test_vectors_match_the_shared_fixture(self):
        # The portal and twin ports are tested against this file: regenerate it with shuttle_sim_vectors.py on purpose.
        expected = json.loads(shuttle_sim_vectors.FIXTURE.read_text(encoding='utf-8'))
        self.assertEqual(json.loads(json.dumps(shuttle_sim_vectors.build(), ensure_ascii=False)), expected)

    def test_trips_follow_plans_with_dwell_and_layover(self):
        fleet = shuttle_sim.Fleet(shuttle_sim_vectors.NETWORK)
        v1 = fleet.by_vehicle['V1']
        self.assertEqual([t['back'] for t in v1[:3]], [False, True, False])
        first = v1[0]['stops']
        self.assertEqual((first[1]['arr'], first[1]['dep']), (424, 425))          # 60 s registered dwell at S2
        self.assertEqual(v1[1]['stops'][0]['dep'], first[-1]['arr'] + 2)          # 2 min layover
        self.assertNotIn('V9', fleet.by_vehicle)                                   # maintenance: no trips
        self.assertEqual({t['basis'] for t in fleet.trips if t['route'] == 'B'}, {'시간표'})
        self.assertEqual(shuttle_sim.Fleet(shuttle_sim_vectors.NETWORK).trips, fleet.trips)   # deterministic

    def test_speed_profile_is_continuous(self):
        a = shuttle_sim.ACCEL_SHARE
        for u in (a, 1 - a):
            self.assertAlmostEqual(shuttle_sim.travelled(u - 1e-7), shuttle_sim.travelled(u + 1e-7), places=5)
        self.assertEqual((shuttle_sim.travelled(0), shuttle_sim.travelled(1)), (0, 1))
        self.assertEqual(shuttle_sim.speed_share(0), 0)

    def test_route_finder_rides_planned_trips(self):
        nodes = [{'id': 'A', 'x': 0, 'y': 0}, {'id': 'B', 'x': 600, 'y': 0}, {'id': 'C', 'x': 600, 'y': 400}]
        links = [{'id': 'AB', 'from_node': 'A', 'to_node': 'B', 'access': '전체', 'direction': '양방향', 'speed_kmh': 20},
                 {'id': 'BC', 'from_node': 'B', 'to_node': 'C', 'access': '전체', 'direction': '양방향', 'speed_kmh': 20}]
        access = [{'target_type': '정류장', 'target': s, 'node': n, 'x': x, 'y': y}
                  for s, n, x, y in (('S1', 'A', 0, 0), ('S2', 'B', 600, 0), ('S3', 'C', 600, 400))]
        network = dict(shuttle_sim_vectors.NETWORK, routes=shuttle_sim_vectors.NETWORK['routes'][:1])
        option = routing.Router({'nodes': nodes, 'links': links, 'access': access, 'places': []}, network) \
            .route('stop:S1', 'stop:S3', 'shuttle', 7 * 60 + 1)['options'][0]
        ride = next(leg for leg in option['legs'] if leg['kind'] == 'ride')
        # 07:00 has left; the next trip from S1 is V1's 07:16 return run (07:10 S3 start + 1 min S2 dwell … arrives 07:18).
        self.assertEqual(ride['vehicle']['id'], ride['trip'].split('-')[-1])
        self.assertEqual(ride['t0'], option['legs'][1]['t1'] if option['legs'][1]['kind'] == 'wait' else ride['t0'])
        self.assertEqual([s['stop'] for s in ride['stop_times']], ['S1', 'S2', 'S3'])
        self.assertEqual(ride['stop_times'][1]['dep'] - ride['stop_times'][1]['arr'], 1)   # dwell is part of the ride
        self.assertAlmostEqual(option['wait_min'] + option['ride_min'] + option['walk_min'], option['total_min'], places=0)


class ShuttleOperationApiTest(unittest.TestCase):
    setUp, bootstrap, login, request, api = (test_app.ShipYardTest.setUp, test_app.ShipYardTest.bootstrap,
                                             test_app.ShipYardTest.login, test_app.ShipYardTest.request,
                                             test_app.ShipYardTest.api)
    drop_schema = staticmethod(test_app.ShipYardTest.drop_schema)

    def test_plans_schedule_and_positions(self):
        with closing(app.connect()) as db, db:
            seed_yard_shuttle.seed(db)
        plans = self.api('shuttle_vehicle_plans')
        self.assertEqual({p['vehicle'] for p in plans}, {'SB-01', 'SB-02', 'SB-03', 'SB-04'})   # SB-05 is under maintenance
        self.assertEqual({p['data_basis'] for p in plans}, {'가정'})
        plan = dict(plans[0], start_stop='MAIN-DOCK')
        self.api('shuttle_vehicle_plans', plan, 400)                       # not a terminal
        self.api('shuttle_vehicle_plans', dict(plans[0], route='B'), 400)   # vehicle belongs to route A
        self.api('shuttle_vehicle_plans', dict(plans[0], data_basis='확정', layover_min=5))
        schedule = self.api('shuttle_schedule')
        self.assertTrue(schedule['assumptions'])
        self.assertEqual({r['route'] for r in schedule['routes']}, {'A', 'B'})
        positions = self.api('shuttle_positions?at=12:07:30')
        states = {v['vehicle']: v['state'] for v in positions['vehicles']}
        self.assertEqual(states['SB-05'], '정비')
        self.assertTrue(all(states[v] not in ('정비', '미배정') for v in ('SB-01', 'SB-02', 'SB-03', 'SB-04')))
        self.assertEqual(self.api('shuttle_positions?at=12:07:30'), positions)   # same time, same state
        self.api('shuttle_positions?at=25:00', expected=400)
        self.api('route_stops_dwell', expected=404)
        leg = self.api('shuttle_route_stops')[1]
        self.api('shuttle_route_stops', {**leg, 'dwell_sec': 900}, 400)
        self.api('shuttle_route_stops', {**leg, 'dwell_sec': 0})


if __name__ == '__main__':
    unittest.main()
