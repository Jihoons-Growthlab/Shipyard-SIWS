import unittest
from contextlib import closing

import app
import auth
import seed_yard_shuttle
import test_app


class ShuttleTest(unittest.TestCase):
    # The ERP request fixture of test_app (temporary SQLite, admin login) without rerunning its tests.
    setUp, bootstrap, login, request, api = (test_app.ShipYardTest.setUp, test_app.ShipYardTest.bootstrap,
                                             test_app.ShipYardTest.login, test_app.ShipYardTest.request,
                                             test_app.ShipYardTest.api)
    drop_schema = staticmethod(test_app.ShipYardTest.drop_schema)

    def seed(self):
        with closing(app.connect()) as db, db:
            seed_yard_shuttle.seed(db)

    def test_seeded_network_joins_stops_legs_and_vehicles(self):
        self.seed()
        self.seed()   # running again replaces the stop order instead of duplicating it
        network = self.api('shuttle_network')
        self.assertEqual(network['coordinates'], 'yard_m')
        self.assertEqual(len(network['stops']), len(seed_yard_shuttle.STOPS))
        routes = {route['id']: route for route in network['routes']}
        self.assertEqual(routes['A']['stops'], ['MAIN-GATE', 'MAIN-ASSY', 'MAIN-DOCK', 'MAIN-PIER'])
        self.assertEqual(routes['A']['run_min'], 17)
        first = routes['A']['legs'][0]
        # The leg path starts and ends on its stops and runs through the via points.
        self.assertEqual(first['path'], [[-171, -150], [-62, -150], [-62, 245], [137.5, 245], [137.5, 300]])
        self.assertEqual(first['length_m'], 109 + 395 + 199.5 + 55)
        self.assertEqual(routes['B']['legs'][-1]['path_source'], '직선 추정')
        self.assertEqual({v['id']: v['route'] for v in network['vehicles']}['SB-05'], None)

    def test_validation(self):
        self.seed()
        self.api('shuttle_routes', {'id': 'C', 'name': '시험', 'color': 'blue', 'first_departure': '07:00',
                                    'last_departure': '08:00', 'headway_min': 10}, 400)
        self.api('shuttle_routes', {'id': 'C', 'name': '시험', 'color': '#123456', 'first_departure': '09:00',
                                    'last_departure': '08:00', 'headway_min': 10}, 400)
        self.api('shuttle_routes', {'id': 'C', 'name': '시험', 'color': '#123456', 'first_departure': '07:00',
                                    'last_departure': '08:00', 'headway_min': 10})
        leg = {'route': 'C', 'stop_seq': 1, 'stop': 'MAIN-GATE', 'run_min': 3, 'path': '', 'path_source': ''}
        self.api('shuttle_route_stops', leg, 400)          # the first stop has no incoming leg
        self.api('shuttle_route_stops', {**leg, 'run_min': None})
        second = {**leg, 'stop_seq': 2, 'stop': 'MAIN-DOCK', 'path_source': '야드 도로'}
        self.api('shuttle_route_stops', {**second, 'path': '1,2;x'}, 400)
        self.api('shuttle_route_stops', {**second, 'stop': 'MAIN-GATE'}, 400)   # same stop twice
        self.api('shuttle_route_stops', {**second, 'path': '10,20; 30,40'})
        legs = self.api('shuttle_network')['routes'][2]['legs']
        self.assertEqual(legs[0]['path'][1:-1], [[10, 20], [30, 40]])
        self.api('shuttle_vehicles', {'id': 'SB-09', 'name': '시험', 'route': 'Z', 'vehicle_type': '대형 버스',
                                      'seats': 40, 'plate_no': '-', 'service_status': '운행'}, 400)

    def test_any_signed_in_user_reads_the_network(self):
        self.seed()
        with closing(app.connect()) as db, db:
            app.insert(db, 'user_groups', id='NONE', name='권한 없음', description='')
            auth.create_account(db, app.insert, app.now(), 'guest', '방문자', 'NONE', 'guest-pass-1')
        token = self.login('guest', 'guest-pass-1')
        self.assertEqual(len(self.api('shuttle_network', token=token)['routes']), 2)
        self.api('shuttle_vehicles', token=token, expected=403)
        self.api('shuttle_network', token='', expected=401)


if __name__ == '__main__':
    unittest.main()
