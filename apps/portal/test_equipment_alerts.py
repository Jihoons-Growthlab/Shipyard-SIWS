"""Equipment alert centre: rules, alert lifecycle, drills and the portal routes against the real ERP code.

Run from apps/portal: python3 -B -m unittest test_equipment_alerts
No network or InfluxDB: measurements come from a fake source, the ERP runs in-process on a temporary SQLite file and the
portal handler is driven without sockets (the same technique as apps/erp/test_app.py).
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / 'erp'))

import equipment_alerts as ea  # noqa: E402

T0 = datetime(2026, 11, 30, 5, 0, 0, tzinfo=timezone.utc).timestamp()   # 14:00 KST


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def sample(asset_id, t, kind='crane', **fields):
    row = {'observed_at': stamp(t), 'asset_id': asset_id, 'kind': kind, 'source': 'simulation', 'position': 0.5,
           'state': '대기', 'speed': 0, 'load': 0, 'hook': 10, 'slew': None, 'luff': None}
    row.update(fields)
    return row


REFERENCE_ROWS = {
    'equipment': [{'id': 'JC-1', 'name': '도크 지브 크레인 1호'}, {'id': 'TP-9', 'name': '트랜스포터 9호'}],
    'equipment_specs': [{'equipment': 'JC-1', 'equipment_type': '지브 크레인', 'capacity_t': 50.0, 'station': 'DOCK'},
                        {'equipment': 'TP-9', 'equipment_type': '트랜스포터', 'capacity_t': 300.0, 'station': None}],
    'crane_kinematics': [{'equipment': 'JC-1', 'boom_m': 50.0, 'pivot_height_m': 30.0, 'luff_min_deg': 15.0,
                          'luff_max_deg': 80.0, 'rest_luff_deg': 70.0, 'staging_offset_m': 15.0, 'danger_margin_m': 5.0}],
    # 50 t up to 20 m, 30 t up to 35 m, 20 t up to 48 m.
    'crane_load_charts': [{'equipment': 'JC-1', 'radius_m': 20.0, 'capacity_t': 50.0},
                          {'equipment': 'JC-1', 'radius_m': 35.0, 'capacity_t': 30.0},
                          {'equipment': 'JC-1', 'radius_m': 48.0, 'capacity_t': 20.0}],
    'crane_assignments': [{'id': 'CRA-1', 'equipment': 'JC-1', 'hull': 'H101', 'block': None, 'crane_work': '의장품 인양',
                           'work_area': 'DOCK', 'work_day': '2026-11-30', 'start_hour': 13, 'hours': 3, 'lift_t': 25.0}],
}
LUFF_30M = 53.13   # boom 50 m · cos(53.13°) = 30 m → 30 t rating


def reference():
    ref = ea.Reference()
    ref.load(REFERENCE_ROWS, now=T0)
    return ref


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.detector = ea.Detector(reference())

    def run_samples(self, rows, now=None):
        return self.detector.process(rows, (now if now is not None else max(ea.parse_time(r['observed_at']) for r in rows)) + 0.5)

    def test_reference_rating_and_limits(self):
        ref = reference()
        rated, basis, radius = ref.rated('JC-1', LUFF_30M)
        self.assertAlmostEqual(radius, 30.0, places=1)
        self.assertEqual(rated, 30.0)
        self.assertIn('정격하중표', basis)
        self.assertEqual(ref.rated('JC-1', 10.0)[0], 0.0)          # beyond the last chart point nothing may be lifted
        self.assertEqual(ref.rated('TP-9')[0], 300.0)              # no chart: equipment rating
        self.assertIsNone(ref.rated('GC-01')[0])                   # demo crane unknown to the ERP: not guessed
        self.assertEqual(ref.speed_limit('JC-1', 'crane')[0], 3.6)
        self.assertEqual(ref.speed_limit('VH-01', 'vehicle')[0], 30.0)
        self.assertEqual(ref.work_at('JC-1', T0)['hull'], 'H101')  # 14:00 KST inside 13:00–16:00
        self.assertIsNone(ref.work_at('JC-1', T0 + 3 * 3600))
        status = ref.status({'JC-1': 'crane', 'GC-01': 'crane', 'VH-01': 'vehicle'})
        self.assertEqual(status['unrated_assets'], ['GC-01'])      # vehicles carry no rated load

    def test_overload_needs_two_samples_and_the_rounding_margin(self):
        # Whole tonnes: a stored 30 t is 29.5–30.5 t, within a 30 t rating; 31 t is at least 30.5 t, over it.
        rows = [sample('JC-1', T0 + i, load=30, luff=LUFF_30M, slew=0.0) for i in range(3)]
        self.assertEqual(self.run_samples(rows), [])
        found = self.run_samples([sample('JC-1', T0 + 3, load=31, luff=LUFF_30M, slew=0.0)])
        self.assertEqual(found, [])                                 # first violating sample: not yet
        self.run_samples([sample('JC-1', T0 + 4, load=30, luff=LUFF_30M, slew=0.0)])   # streak broken
        self.run_samples([sample('JC-1', T0 + 5, load=31, luff=LUFF_30M, slew=0.0)])
        found = self.run_samples([sample('JC-1', T0 + 6, load=34, luff=LUFF_30M, slew=0.0, state='인양')])
        self.assertEqual([f['rule'] for f in found], ['overload'])
        self.assertEqual(found[0]['severity'], 'critical')          # 34 / 30 = 113 %
        self.assertEqual(found[0]['detail']['work']['id'], 'CRA-1')
        self.assertIn('반경 30.0 m', found[0]['detail']['rated_basis'])

    def test_unrated_equipment_is_not_judged(self):
        rows = [sample('GC-01', T0 + i, load=999) for i in range(5)]
        self.assertEqual([f for f in self.run_samples(rows) if f['rule'] == 'overload'], [])

    def test_slew_rate_wraps_around_and_flags_fast_turns(self):
        rows = [sample('JC-1', T0 + i, slew=(358.0 + 2.0 * i) % 360, luff=60.0) for i in range(4)]   # 2 °/s across 0°
        self.assertEqual(self.run_samples(rows), [])
        rows = [sample('JC-1', T0 + 4 + i, slew=(4.0 + 10.0 * (i + 1)) % 360, luff=60.0) for i in range(3)]
        found = [f for f in self.run_samples(rows) if f['rule'] == 'slew']
        self.assertEqual(len(found), 2)                             # the 2nd and 3rd fast interval
        self.assertEqual(found[0]['value'], 10.0)
        self.assertEqual(found[0]['severity'], 'critical')          # 10 ≥ 1.5 × 6 °/s

    def test_rates_skip_samples_far_apart(self):
        rows = [sample('JC-1', T0, slew=0.0), sample('JC-1', T0 + 30, slew=90.0), sample('JC-1', T0 + 60, slew=180.0)]
        self.assertEqual([f for f in self.run_samples(rows, T0 + 60) if f['rule'] == 'slew'], [])

    def test_maintenance_motion(self):
        rows = [sample('JC-1', T0 + i, state='정비', slew=10.0 + 2 * i, speed=0) for i in range(3)]
        found = [f for f in self.run_samples(rows) if f['rule'] == 'slew']
        self.assertTrue(found and found[0]['detail']['maintenance'])
        self.assertIn('정비 중 선회', found[0]['summary'])
        rows = [sample('JC-1', T0 + 10 + i, state='정비', slew=14.0, speed=1.2) for i in range(2)]
        self.assertEqual([f['summary'] for f in self.run_samples(rows) if f['rule'] == 'speed'][0].split(' · ')[0],
                         '도크 지브 크레인 1호 정비 중 이동')

    def test_speed_limit_by_equipment_type(self):
        rows = [sample('TP-9', T0 + i, kind='heavy', speed=9) for i in range(3)]      # transporter 10 km/h
        self.assertEqual(self.run_samples(rows), [])
        rows = [sample('TP-9', T0 + 3 + i, kind='heavy', speed=13) for i in range(2)]
        found = self.run_samples(rows)
        self.assertEqual([(f['rule'], f['severity'], f['limit']) for f in found], [('speed', 'critical', 10.0)])
        rows = [sample('VH-01', T0 + i, kind='vehicle', speed=28) for i in range(3)]   # unregistered vehicle 30 km/h
        self.assertEqual(self.run_samples(rows), [])

    def feed(self, seconds, silent=(), assets=('A', 'B', 'C')):
        return [sample(a, T0 + s, kind='vehicle') for s in seconds for a in assets if (a, s) not in silent]

    def test_signal_gap_while_others_report(self):
        silent = {('B', s) for s in range(5, 25)}
        found = [f for f in self.run_samples(self.feed(range(0, 30), silent), T0 + 30) if f['rule'] == 'signal']
        self.assertEqual([(f['asset_id'], f['value'], f['ended_at']) for f in found], [('B', 21.0, T0 + 25)])
        self.assertEqual(found[0]['severity'], 'warning')

    def test_paused_feed_is_not_a_lost_signal(self):
        rows = self.feed(range(0, 5)) + self.feed(range(120, 125))     # collection stopped for two minutes
        self.assertEqual([f for f in self.run_samples(rows, T0 + 125) if f['rule'] == 'signal'], [])
        self.assertEqual(self.detector._check_silence(T0 + 60), [])  # nobody reporting: no per-asset alert

    def test_silent_asset_while_feed_is_live(self):
        self.run_samples(self.feed(range(0, 5)), T0 + 5)
        found = self.run_samples(self.feed(range(5, 70), assets=('A', 'C')), T0 + 70)
        silent = [f for f in found if f['rule'] == 'signal']
        self.assertEqual([(f['asset_id'], f['severity']) for f in silent], [('B', 'critical')])   # 66 s ≥ 60 s

    def test_streaks_do_not_carry_across_missing_samples(self):
        self.run_samples([sample('TP-9', T0, kind='heavy', speed=13)])
        found = self.run_samples([sample('TP-9', T0 + 30, kind='heavy', speed=13)])
        self.assertEqual([f['rule'] for f in found], [])

    def test_reprocessing_the_same_window_adds_nothing(self):
        rows = [sample('TP-9', T0 + i, kind='heavy', speed=13) for i in range(4)]
        self.assertEqual(len(self.run_samples(rows)), 3)
        self.assertEqual(self.run_samples(rows), [])


class StoreTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = ea.Store(Path(directory.name) / 'alerts.sqlite3')
        self.detector = ea.Detector(reference())

    def cycle(self, rows, now):
        found = self.detector.process(rows, now)
        self.store.apply(found)
        self.store.resolve(self.detector, now, True, True)
        return found

    def speeding(self, start, seconds, speed=13, asset='TP-9'):
        return [sample(asset, T0 + start + i, kind='heavy', speed=speed) for i in range(seconds)]

    def test_lifecycle_open_update_resolve_reopen(self):
        self.cycle(self.speeding(0, 5), T0 + 5)
        alerts = self.store.list('active')
        self.assertEqual(len(alerts), 1)
        self.assertEqual((alerts[0]['rule'], alerts[0]['number'], alerts[0]['opened_at']), ('speed', 'ALR-000001', stamp(T0 + 1)))
        self.cycle(self.speeding(5, 5, speed=15), T0 + 10)
        alert = self.store.get(1)
        self.assertEqual((alert['peak'], alert['last_at'], alert['status']), (15.0, stamp(T0 + 9), 'active'))
        self.cycle(self.speeding(10, 10, speed=5), T0 + 20)         # 10 s compliant: not yet clear
        self.assertEqual(self.store.get(1)['status'], 'active')
        self.cycle(self.speeding(20, 10, speed=5), T0 + 30)
        alert = self.store.get(1)
        self.assertEqual((alert['status'], alert['resolved_at'], alert['duration_s']), ('resolved', stamp(T0 + 10), 9))
        self.cycle(self.speeding(30, 3), T0 + 33)                   # again 20 s later: same alert, second occurrence
        alert = self.store.get(1)
        self.assertEqual((alert['status'], alert['occurrences'], len(self.store.list())), ('active', 2, 1))
        self.cycle(self.speeding(33, 20, speed=5), T0 + 53)
        self.cycle(self.speeding(53, 100, speed=5), T0 + 153)
        self.cycle(self.speeding(153, 3), T0 + 156)                 # long after: a new alert
        self.assertEqual([a['id'] for a in self.store.list()], [2, 1])

    def test_repeats_in_one_crane_assignment_stay_one_alert(self):
        def lift(start):
            return [sample('JC-1', T0 + start + i, load=34 if i < 4 else 0, luff=LUFF_30M, slew=0.0) for i in range(30)]
        for k in range(3):   # three lifts 10 minutes apart inside CRA-1
            self.cycle(lift(600 * k), T0 + 600 * k + 30)
        alerts = self.store.list()
        self.assertEqual(len(alerts), 1)
        self.assertEqual((alerts[0]['occurrences'], alerts[0]['detail']['work']['id']), (3, 'CRA-1'))

    def test_signal_alert_resolves_when_samples_return(self):
        rows = [sample(a, T0 + s, kind='vehicle') for s in range(5) for a in 'AB']
        self.cycle(rows, T0 + 5)
        self.cycle([sample('A', T0 + s, kind='vehicle') for s in range(5, 30)], T0 + 30)
        active = self.store.list('active')
        self.assertEqual([(a['asset_id'], a['rule']) for a in active], [('B', 'signal')])
        self.assertEqual(active[0]['opened_at'], stamp(T0 + 14))     # last sample + 10 s, not when noticed
        rows = [sample(a, T0 + s, kind='vehicle') for s in range(30, 35) for a in 'AB']
        self.cycle(rows, T0 + 35)
        alert = self.store.get(active[0]['id'])
        self.assertEqual((alert['status'], alert['resolved_at']), ('resolved', stamp(T0 + 30)))
        self.assertEqual(alert['summary'], 'B 신호 26초 끊김 후 복구')

    def test_acknowledge_and_ncr_link_once(self):
        self.cycle(self.speeding(0, 3), T0 + 3)
        account = {'id': 'kim', 'name': '김안전'}
        self.assertEqual(self.store.acknowledge(1, account, T0 + 4)['ack_name'], '김안전')
        self.assertEqual(self.store.acknowledge(1, {'id': 'lee'}, T0 + 5)['ack_by'], 'kim')   # first ack kept
        self.assertTrue(self.store.link_ncr(1, 'NCR-000009', account, T0 + 6))
        self.assertFalse(self.store.link_ncr(1, 'NCR-000010', account, T0 + 7))
        summary = self.store.summary(T0 + 8)
        self.assertEqual((summary['warning'] + summary['critical'], summary['unacked'], summary['today']), (1, 0, 1))


class FakeFeed:
    def __init__(self):
        self.collecting = True
        self.written = []

    def collection_status(self):
        return self.collecting

    def write(self, samples):
        self.written.append(list(samples))


class CenterTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.rows = []
        self.now = T0
        self.feed = FakeFeed()
        self.center = ea.AlertCenter(self.feed, 'http://127.0.0.1:9/', Path(directory.name) / 'a.sqlite3',
                                     source=lambda start: [r for r in self.rows if ea.parse_time(r['observed_at']) >= start],
                                     clock=lambda: self.now)
        self.center.reference.load(REFERENCE_ROWS, now=T0)
        self.center.wrap_feed()

    def test_whole_feed_silent_while_collecting(self):
        self.rows = [sample('A', T0 + s, kind='vehicle') for s in range(5)]
        self.now = T0 + 5
        self.center.tick()                      # collection just seen on: grace period
        self.now = T0 + 40
        self.center.tick()
        active = self.center.store.list('active')
        self.assertEqual([(a['asset_id'], a['rule']) for a in active], [('FEED', 'signal')])
        self.feed.collecting = False            # stopped on purpose: resolved, no new alert
        self.now = T0 + 45
        self.center.tick()
        self.assertEqual(self.center.store.list('active'), [])

    def test_drills_alter_the_written_samples(self):
        now = self.now
        store = self.center.store
        store.start_drill('JC-1', 'overload', 30, {'id': 'admin'}, now)
        store.start_drill('TP-9', 'signal', 30, {'id': 'admin'}, now)
        store.start_drill('LC-2', 'speed', 30, {'id': 'admin'}, now)
        store.start_drill('LC-3', 'slew', 30, {'id': 'admin'}, now)
        self.assertIsNone(store.start_drill('JC-1', 'speed', 30, {'id': 'admin'}, now))   # one drill per asset
        self.center.refresh_drills()
        second = int(now)
        self.feed.write([('JC-1', 'crane', second, 0.5, '대기', 0, 0, 16, 0.0, LUFF_30M),
                         ('TP-9', 'heavy', second, 0.2, '주행', 6, 40, None),
                         ('LC-2', 'crane', second, 0.5, '대기', 0, 0, 16, 10.0, 60.0),
                         ('GC-01', 'crane', second, 0.5, '이송', 4, 82, 12),
                         ('LC-3', 'crane', second, 0.5, '대기', 0, 0, 16, 10.0, 60.0)])
        written = {s[0]: s for s in self.feed.written[-1]}
        self.assertNotIn('TP-9', written)                                    # lost signal
        self.assertEqual(written['JC-1'][6], 37)                             # ceil(30 × 1.2) + 1 over the 30 t rating
        self.assertEqual(written['JC-1'][4], '인양')
        self.assertEqual(written['LC-2'][5], 117)                            # unregistered crane 5 km/h × 1.4, in m/min
        self.assertEqual(written['GC-01'], ('GC-01', 'crane', second, 0.5, '이송', 4, 82, 12))
        self.assertIn(written['LC-3'][8], (35.0, 345.0))                     # ±25° every second
        self.now = now + 31                                                  # drills end by themselves
        self.feed.write([('TP-9', 'heavy', second + 31, 0.2, '주행', 6, 40, None)])
        self.assertEqual(len(self.feed.written[-1]), 1)

    def test_reference_from_the_monitor_crane_plan_and_retry_backoff(self):
        center = self.center
        center.reference = ea.Reference()
        center.detector.reference = center.reference
        self.feed.crane_plan = lambda: {key: REFERENCE_ROWS[key] for key in
                                        ('equipment', 'equipment_specs', 'crane_kinematics', 'crane_assignments')}
        center.tick()
        self.assertEqual(center.reference.rated('JC-1', LUFF_30M)[0], 50.0)   # equipment rating, no chart yet
        self.assertEqual(center.reference.missing, ['crane_load_charts'])
        calls = []

        def failing(method, path, authorization, body=None):
            calls.append(path)
            return 500, {'error': 'x'}
        center.erp_request = failing
        center.refresh_reference('Bearer t')
        center.refresh_reference('Bearer t')
        self.assertEqual(calls, ['/api/equipment'])                             # backed off after a failure

    def test_ncr_draft_text(self):
        rows = [sample('JC-1', T0 + i, load=34, luff=LUFF_30M, slew=0.0, state='인양') for i in range(3)]
        self.center.store.apply(self.center.detector.process(rows, T0 + 3))
        draft = self.center.ncr_draft(self.center.store.get(1))
        self.assertEqual((draft['hull'], draft['disposition'], draft['raised_day']), ('H101', '수리', '2026-11-30'))
        self.assertIn('도크 지브 크레인 1호(JC-1) 정격하중 초과', draft['description'])
        self.assertIn('발생 2026-11-30 14:00:01 KST', draft['description'])
        self.assertIn('크레인 배정 CRA-1', draft['description'])
        self.assertIn('source=simulation', draft['description'])
        self.assertLessEqual(len(draft['description']), 1000)


# ------------------------------------------------------------------ portal routes against the real ERP

class Wire:
    """A socket stand-in for BaseHTTPRequestHandler (apps/erp/test_app.py)."""

    def __init__(self, request):
        self.input, self.output = io.BytesIO(request), io.BytesIO()

    def sendall(self, data):
        self.output.write(data)

    def makefile(self, mode, *args):
        return self.input if mode == 'rb' else self.output


def exchange(handler_class, method, path, body=None, headers=None):
    payload = b'' if body is None else json.dumps(body).encode()
    lines = [f'{method} {path} HTTP/1.0', f'Content-Length: {len(payload)}']
    if body is not None:
        lines.append('Content-Type: application/json')
    lines += [f'{k}: {v}' for k, v in (headers or {}).items()]
    wire = Wire(('\r\n'.join(lines) + '\r\n\r\n').encode() + payload)
    handler_class(wire, ('127.0.0.1', 0), None)
    head, data = wire.output.getvalue().split(b'\r\n\r\n', 1)
    status = int(head.split()[1])
    return status, (json.loads(data) if b'application/json' in head else data)


class PortalRoutesTest(unittest.TestCase):
    """The documented portal wiring (docs/handoffs/equipment-alerts.md) on a subclass of the unmodified portal."""

    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        # Once portal.py creates its own alert centre on import, keep its SQLite file out of the working tree.
        os.environ.setdefault('SIWS_ALERTS_DB', str(Path(cls.directory.name) / 'portal-alerts.sqlite3'))
        import app
        import auth
        import cache
        import portal
        cls.app, cls.auth, cls.portal = app, auth, portal
        cls.saved = (app.DATABASE, app.STORE, auth.PBKDF2_ITERATIONS)
        app.DATABASE = Path(cls.directory.name) / 'erp.sqlite3'
        app.STORE = cache.MemoryStore()
        auth.PBKDF2_ITERATIONS = 1000
        with closing(app.connect()) as db, db:
            db.executescript(app.SCHEMA)
            app.seed(db)
            auth.ensure_groups(db, app.insert)
            auth.create_account(db, app.insert, app.now(), 'admin', '관리자', auth.ADMIN_GROUP, 'admin-pass-1')

        class QuietErp(app.Handler):
            def log_message(self, *args):
                pass
        cls.Erp = QuietErp
        status, body = exchange(QuietErp, 'POST', '/api/login', {'id': 'admin', 'password': 'admin-pass-1'})
        assert status == 200, body
        cls.token = body['token']

    @classmethod
    def tearDownClass(cls):
        cls.app.DATABASE, cls.app.STORE, cls.auth.PBKDF2_ITERATIONS = cls.saved
        cls.directory.cleanup()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.feed = FakeFeed()
        self.rows = []
        center = ea.AlertCenter(self.feed, 'http://127.0.0.1:9/', Path(directory.name) / 'a.sqlite3',
                                source=lambda start: list(self.rows), clock=lambda: T0 + 10)
        erp = self.Erp

        def erp_request(method, path, authorization, body=None):
            headers = {'Authorization': authorization} if authorization else {}
            return exchange(erp, method, path, body, headers)
        center.erp_request = erp_request
        self.center = center

        class Portal(self.portal.Portal):
            def log_message(self, *args):
                pass

            def allowed_host(self):
                return True

            def equipment_account(self):
                status, body = erp_request('GET', '/api/me', self.headers.get('Authorization', ''))
                if status == 200:
                    return body
                self.send(401, {'error': 'SIWS에 로그인하세요.'})
                return None

            def do_GET(self):
                if ea.handle_get(self, center):
                    return
                return super().do_GET()

            def do_POST(self):
                if self.headers.get('Origin') != f"http://{self.headers.get('Host')}":
                    return self.send(403, {'message': '대시보드에서 요청하세요.'})
                if ea.handle_post(self, center):
                    return
                return super().do_POST()
        self.Portal = Portal

    def call(self, method, path, body=None, token=None):
        headers = {'Host': '127.0.0.1:8080', 'Origin': 'http://127.0.0.1:8080'}
        token = self.token if token is None else token
        if token:
            headers['Authorization'] = 'Bearer ' + token
        return exchange(self.Portal, method, path, body, headers)

    def raise_alert(self):
        today = date.today().isoformat()
        self.center.reference.load({**REFERENCE_ROWS, 'crane_assignments': [
            {**REFERENCE_ROWS['crane_assignments'][0], 'work_day': '2026-11-30'}]}, now=T0)
        self.center.reference_read_at = 1e18          # keep this reference (the seed ERP has no rail cranes)
        rows = [sample('JC-1', T0 + i, load=34, luff=LUFF_30M, slew=0.0, state='인양') for i in range(3)]
        self.center.store.apply(self.center.detector.process(rows, T0 + 3))
        return today

    def test_page_and_login(self):
        status, page = self.call('GET', '/equipment/alerts')
        self.assertEqual(status, 200)
        self.assertIn('설비 이상 알림'.encode(), page)
        self.assertEqual(self.call('GET', '/equipment/alerts/data', token='')[0], 401)
        self.assertEqual(self.call('GET', '/equipment/')[0], 200)                 # existing monitor still served

    def test_reference_read_with_the_session(self):
        self.center.refresh_reference('Bearer ' + self.token, force=True)
        self.assertIsNotNone(self.center.reference.loaded_at)
        self.assertEqual(self.center.reference.missing, [])

    def test_list_ack_draft_and_ncr_through_the_erp(self):
        today = self.raise_alert()
        status, data = self.call('GET', '/equipment/alerts/data?status=active')
        self.assertEqual(status, 200)
        self.assertEqual([a['rule'] for a in data['alerts']], ['overload'])
        self.assertTrue(data['can_write_ncr'] and data['drills']['can_manage'])
        alert_id = data['alerts'][0]['id']
        status, body = self.call('POST', f'/equipment/alerts/{alert_id}/ack', {})
        self.assertEqual((status, body['alert']['ack_by']), (200, 'admin'))
        status, body = self.call('GET', f'/equipment/alerts/{alert_id}/ncr-draft')
        self.assertEqual(status, 200)
        draft = body['draft']
        self.assertEqual(draft['hull'], 'H101')
        form = {key: draft[key] for key in ('hull', 'block', 'description', 'cause', 'disposition')}
        form['raised_day'] = today
        status, body = self.call('POST', f'/equipment/alerts/{alert_id}/ncr', form)
        self.assertEqual(status, 201, body)
        ncr_id = body['ncr']
        self.assertTrue(ncr_id.startswith('NCR'))
        self.assertEqual(body['alert']['ncr_id'], ncr_id)
        self.assertEqual(body['alert']['ack_by'], 'admin')
        status, ncrs = exchange(self.Erp, 'GET', '/api/ncrs', headers={'Authorization': 'Bearer ' + self.token})
        created = next(n for n in ncrs if n['id'] == ncr_id)
        self.assertEqual((created['hull'], created['disposition'], created['closed_day']), ('H101', '수리', None))
        self.assertIn('정격하중 초과', created['description'])
        status, body = self.call('POST', f'/equipment/alerts/{alert_id}/ncr', form)
        self.assertEqual((status, body['ncr']), (409, ncr_id))                   # one NCR per alert

    def test_erp_validation_is_passed_through(self):
        self.raise_alert()
        form = {'hull': 'H101', 'description': '시험', 'disposition': '수리', 'raised_day': '2099-01-01'}
        status, body = self.call('POST', '/equipment/alerts/1/ncr', form)
        self.assertEqual(status, 400)
        self.assertIn('발행일', body['error'])
        self.assertIsNone(self.center.store.get(1)['ncr_id'])
        self.assertEqual(self.call('POST', '/equipment/alerts/1/ncr', {**form, 'point': 'x'})[0], 400)
        self.assertEqual(self.call('POST', '/equipment/alerts/99/ack', {})[0], 404)

    def test_drill_routes_are_admin_only_and_need_collection(self):
        self.rows = [sample('JC-1', T0 + i, load=0, luff=LUFF_30M, slew=0.0) for i in range(3)]
        self.center.reference.load(REFERENCE_ROWS, now=T0)
        self.center.reference_read_at = 1e18
        self.center.tick()
        status, body = self.call('POST', '/equipment/alerts/drills', {'asset_id': 'JC-1', 'rule': 'overload', 'seconds': 20})
        self.assertEqual(status, 201, body)
        status, data = self.call('GET', '/equipment/alerts/data')
        self.assertEqual([d['asset_id'] for d in data['drills']['active']], ['JC-1'])
        self.assertEqual(data['drills']['assets'][0]['rules'], ['overload', 'slew', 'speed', 'signal'])
        self.assertEqual(self.call('POST', '/equipment/alerts/drills', {'asset_id': 'JC-1', 'rule': 'speed', 'seconds': 20})[0], 409)
        self.assertEqual(self.call('POST', '/equipment/alerts/drills/stop', {'id': body['drill']})[0], 200)
        self.assertEqual(self.call('POST', '/equipment/alerts/drills', {'asset_id': 'JC-1', 'rule': 'speed', 'seconds': 999})[0], 400)
        self.assertEqual(self.call('POST', '/equipment/alerts/drills', {'asset_id': 'NOPE', 'rule': 'speed'})[0], 400)
        self.feed.collecting = False
        self.assertEqual(self.call('POST', '/equipment/alerts/drills', {'asset_id': 'JC-1', 'rule': 'speed'})[0], 409)

    def test_cross_site_post_is_refused(self):
        headers = {'Host': '127.0.0.1:8080', 'Origin': 'http://evil.example', 'Authorization': 'Bearer ' + self.token}
        self.assertEqual(exchange(self.Portal, 'POST', '/equipment/alerts/1/ack', {}, headers)[0], 403)


if __name__ == '__main__':
    unittest.main()
