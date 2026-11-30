import unittest
from contextlib import closing

import app
import auth
import routing
import seed_spatial
import seed_yard_shuttle
import test_app


def link(key, a, b, **extra):
    return {'id': key, 'from_node': a, 'to_node': b, 'access': '전체', 'direction': '양방향', 'speed_kmh': 20, **extra}


# A square block road: A(0,0) B(700,0) C(700,700) D(0,700); stops on A and C.
NODES = [{'id': 'A', 'x': 0, 'y': 0}, {'id': 'B', 'x': 700, 'y': 0}, {'id': 'C', 'x': 700, 'y': 700}, {'id': 'D', 'x': 0, 'y': 700}]
LINKS = [link('AB', 'A', 'B'), link('BC', 'B', 'C'), link('CD', 'C', 'D'), link('DA', 'D', 'A')]
ACCESS = [{'target_type': '정류장', 'target': 'S1', 'node': 'A', 'x': 0, 'y': 0},
          {'target_type': '정류장', 'target': 'S2', 'node': 'C', 'x': 700, 'y': 700},
          {'target_type': '시설', 'target': 'F1', 'node': 'A', 'x': -10, 'y': 0},
          {'target_type': '시설', 'target': 'F2', 'node': 'C', 'x': 710, 'y': 700}]
PLACES = [{'ref': 'place:F1', 'name': '공장 1', 'x': -30, 'y': 0}, {'ref': 'place:F2', 'name': '공장 2', 'x': 730, 'y': 700}]


def shuttle(source='야드 도로', first='08:00'):
    return {'stops': [{'id': 'S1', 'name': '정류장 1', 'x': 0, 'y': 0}, {'id': 'S2', 'name': '정류장 2', 'x': 700, 'y': 700}],
            'routes': [{'id': 'R', 'name': '순환', 'color': '#123456', 'first_departure': first, 'last_departure': '20:00',
                        'headway_min': 10, 'stops': ['S1', 'S2'],
                        'legs': [{'from': 'S1', 'to': 'S2', 'run_min': 4, 'length_m': 1400, 'path_source': source,
                                  'path': [[0, 0], [700, 0], [700, 700]]}]}]}


def router(links=LINKS, network=None):
    return routing.Router({'nodes': NODES, 'links': links, 'access': ACCESS, 'places': PLACES}, network or shuttle())


class RoutingTest(unittest.TestCase):
    def test_walk_shuttle_and_vehicle(self):
        result = router().route('place:F1', 'place:F2', 'all', 8 * 60 + 3)
        modes = {o['mode']: o for o in result['options']}
        walk, ride, car = modes['walk'], modes['shuttle'], modes['vehicle']
        self.assertAlmostEqual(walk['distance_m'], 10 + 1400 + 10)
        self.assertAlmostEqual(walk['total_min'], round(1420 / routing.WALK_M_PER_MIN, 1))
        # Walk to the stop, wait for the 08:10 bus, ride 4 minutes, walk to the door.
        self.assertEqual([leg['kind'] for leg in ride['legs']], ['walk', 'wait', 'ride', 'walk'])
        self.assertEqual(ride['legs'][2]['start'], '08:10')
        self.assertEqual(ride['arrive'], '08:14')
        self.assertTrue(ride['fastest'])
        self.assertFalse(walk['fastest'])
        self.assertEqual(ride['transfers'], 0)
        self.assertEqual(car['legs'][1]['kind'], 'drive')
        # The joined path starts at the origin door and ends at the destination door.
        self.assertEqual(ride['path_xy'][:2], [-10, 0])
        self.assertEqual(ride['path_xy'][-2:], [710, 700])

    def test_one_way_and_closed_links(self):
        one_way = [link('AB', 'A', 'B', direction='역방향'), *LINKS[1:]]
        result = router(one_way).route('place:F1', 'place:F2', 'vehicle', 600)
        # Vehicles go round the other way (A→D→C); pedestrians still use A→B.
        drive = result['options'][0]['legs'][1]
        self.assertEqual(drive['path'][1], [0, 700])
        walk = router(one_way).route('place:F1', 'place:F2', 'walk', 600)['options'][0]
        self.assertEqual(walk['legs'][0]['path'][2], [700, 0])
        closed = [link(l['id'], l['from_node'], l['to_node'], access='통행 금지') for l in LINKS]
        result = router(closed).route('place:F1', 'place:F2', 'all', 600)
        self.assertEqual(result['options'], [])
        self.assertEqual(len(result['notes']), 3)

    def test_straight_estimate_is_never_ridden_and_service_hours(self):
        result = router(network=shuttle('직선 추정')).route('place:F1', 'place:F2', 'shuttle', 8 * 60)
        self.assertEqual(result['options'], [])
        result = router().route('place:F1', 'place:F2', 'shuttle', 21 * 60)
        self.assertIn('셔틀', result['notes'][0])

    def test_map_point_snapping(self):
        result = router().route('xy:350,40', 'place:F2', 'walk', 600)
        legs = result['options'][0]['legs']
        self.assertEqual(legs[0]['path'][:2], [[350, 40], [350, 0]])
        with self.assertRaises(routing.RouteError):
            router().route('xy:350,400', 'place:F2', 'walk', 600)   # 350 m from every road
        with self.assertRaises(routing.RouteError):
            router().route('place:NOPE', 'place:F2', 'walk', 600)

    def test_transfer_between_routes(self):
        network = shuttle()
        network['stops'].append({'id': 'S3', 'name': '정류장 3', 'x': 0, 'y': 700})
        network['routes'].append({'id': 'Q', 'name': '연결', 'color': '#654321', 'first_departure': '08:00',
                                  'last_departure': '20:00', 'headway_min': 10, 'stops': ['S2', 'S3'],
                                  'legs': [{'from': 'S2', 'to': 'S3', 'run_min': 2, 'length_m': 700,
                                            'path_source': '야드 도로', 'path': [[700, 700], [0, 700]]}]})
        access = ACCESS + [{'target_type': '정류장', 'target': 'S3', 'node': 'D', 'x': 0, 'y': 700},
                           {'target_type': '시설', 'target': 'F3', 'node': 'D', 'x': 0, 'y': 710}]
        r = routing.Router({'nodes': NODES, 'links': [link('AB', 'A', 'B'), link('BC', 'B', 'C'), link('CD', 'C', 'D')],
                            'access': access, 'places': PLACES + [{'ref': 'place:F3', 'name': '공장 3', 'x': 0, 'y': 730}]},
                           network)
        option = r.route('place:F1', 'place:F3', 'shuttle', 8 * 60)['options'][0]
        self.assertEqual([leg.get('route') for leg in option['legs'] if leg['kind'] == 'ride'], ['R', 'Q'])
        self.assertEqual(option['transfers'], 1)


class SpatialApiTest(unittest.TestCase):
    setUp, bootstrap, login, request, api = (test_app.ShipYardTest.setUp, test_app.ShipYardTest.bootstrap,
                                             test_app.ShipYardTest.login, test_app.ShipYardTest.request,
                                             test_app.ShipYardTest.api)
    drop_schema = staticmethod(test_app.ShipYardTest.drop_schema)

    def test_road_network_editing_and_route_api(self):
        with closing(app.connect()) as db, db:
            seed_yard_shuttle.seed(db)
        self.api('road_nodes', {'id': 'N1', 'name': '', 'x': -171, 'y': -150, 'node_kind': '끝점'})
        self.api('road_nodes', {'id': 'N2', 'name': '', 'x': 137.5, 'y': -150, 'node_kind': '끝점'})
        self.api('road_nodes', {'id': 'N3', 'name': '', 'x': 137.5, 'y': 300, 'node_kind': '끝점'})
        road = {'id': 'L1', 'from_node': 'N1', 'to_node': 'N2', 'name': '', 'width_m': 10, 'access': '전체',
                'direction': '양방향', 'speed_kmh': 20, 'link_kind': '일반 도로', 'data_source': '현장 확인', 'path': ''}
        self.api('road_links', {**road, 'direction': '옆방향'}, 400)
        self.api('road_links', {**road, 'to_node': 'N1'}, 400)
        self.api('road_links', road)
        self.api('road_links', {**road, 'id': 'L2', 'from_node': 'N2', 'to_node': 'N3', 'path': '137.5,0'})
        self.api('road_access', {'id': 'X1', 'target_type': '정류장', 'target': 'MAIN-GATE', 'node': 'N1', 'x': -171, 'y': -150})
        self.api('road_access', {'id': 'X2', 'target_type': '정류장', 'target': 'MAIN-ASSY', 'node': 'N3', 'x': 137.5, 'y': 300})
        self.api('road_access', {'id': 'X3', 'target_type': '정류장', 'target': 'NOPE', 'node': 'N3', 'x': 0, 'y': 0}, 400)
        self.api('road_access', {'id': 'X3', 'target_type': '정류장', 'target': 'MAIN-DOCK', 'node': 'N3', 'x': 137.5, 'y': 100}, 400)
        network = self.api('spatial_network')
        self.assertEqual({l['id']: l['length_m'] for l in network['links']}, {'L1': 308.5, 'L2': 450.0})
        self.assertEqual(next(l for l in network['links'] if l['id'] == 'L2')['path_xy'], [137.5, -150, 137.5, 0, 137.5, 300])
        self.assertTrue(next(p for p in network['places'] if p['ref'] == 'stop:MAIN-GATE')['routable'])
        route = self.api('route?from=stop:MAIN-GATE&to=stop:MAIN-ASSY&mode=walk&at=08:00')
        self.assertEqual(route['options'][0]['distance_m'], 758.5)
        self.api('route?from=stop:MAIN-GATE&to=stop:MAIN-ASSY&at=25:00', expected=400)
        self.api('road_node_remove', {'id': 'N3'}, 400)   # still used by L2 and X2
        self.api('road_access_remove', {'id': 'X2'})
        self.api('road_link_remove', {'id': 'L2'})
        self.api('road_node_remove', {'id': 'N3'})
        # Any signed-in user reads the network and asks for routes; editing needs the menu.
        with closing(app.connect()) as db, db:
            app.insert(db, 'user_groups', id='NONE', name='권한 없음', description='')
            auth.create_account(db, app.insert, app.now(), 'guest', '방문자', 'NONE', 'guest-pass-1')
        token = self.login('guest', 'guest-pass-1')
        self.assertEqual(len(self.api('spatial_network', token=token)['links']), 1)
        self.api('route?from=stop:MAIN-GATE&to=xy:0,-140&mode=walk', token=token)
        self.api('road_nodes', {'id': 'N9', 'name': '', 'x': 0, 'y': 0, 'node_kind': '끝점'}, 403, token=token)
        self.api('route?from=stop:MAIN-GATE&to=xy:0,-140', token='', expected=401)

    def test_south_supplement_stays_clear_of_facilities(self):
        # plan() raises if a supplemented road overlaps any facility other than a pier root.
        facilities = [{'location': 'FLEET-DK', 'kind': '도크', 'x': 979.56, 'y': 598.59, 'heading_deg': 292, 'size_x_m': 180, 'size_y_m': 45},
                      {'location': 'FLEET-FAB', 'kind': '작업장', 'x': 908.06, 'y': 602.06, 'heading_deg': 22, 'size_x_m': 65, 'size_y_m': 45},
                      {'location': 'FLEET-ST', 'kind': '창고', 'x': 1230.09, 'y': 645.88, 'heading_deg': 22, 'size_x_m': 65, 'size_y_m': 45},
                      {'location': 'FLEET-Q', 'kind': '안벽', 'x': 1275.04, 'y': 534.62, 'heading_deg': 292, 'size_x_m': 180, 'size_y_m': 45}]
        nodes, links, access, stops, warnings = seed_spatial.plan({'roads': []}, facilities, [])
        self.assertEqual(warnings, [])
        self.assertEqual({l['data_source'] for l in links}, {'배치 기준 보완'})
        self.assertEqual({a['target'] for a in access}, {f['location'] for f in facilities})
        self.assertTrue(all(len(n['id']) == 6 for n in nodes))


if __name__ == '__main__':
    unittest.main()
