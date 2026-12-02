from datetime import date
import sqlite3
import unittest

import app
import fieldwork
import hull_progress_dashboard as dashboard


class HullProgressDashboardTest(unittest.TestCase):
    def test_subcontractor_accounts_cannot_read_every_hull(self):
        # Subcontractor routes are cut to fieldwork.CONTRACTOR_ROUTES; the all-hull totals must stay outside them.
        self.assertFalse(dashboard.REQUIRED_ROUTES <= fieldwork.CONTRACTOR_ROUTES)

    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys = ON')
        self.db.executescript(app.SCHEMA)
        self.db.execute("INSERT INTO hulls VALUES ('H1', '실적 호선'), ('H2', '미등록 호선')")
        self.db.execute("INSERT INTO locations VALUES ('D1', '도크', '도크')")
        self.db.execute("INSERT INTO centers VALUES ('C1', '센터', 8)")

    def add_block(self, block, forecast='2026-11-29', planned=True):
        self.db.execute("INSERT INTO blocks VALUES (?, 'H1', 'D1')", (block,))
        self.db.execute("""INSERT INTO block_stages VALUES (?, ?, '조립', 'C1', 10,
                        '2026-11-28', '2026-11-28', NULL)""", ('stage-' + block, block))
        if planned:
            self.db.execute("INSERT INTO erection_plans VALUES (?, ?, 'D1', '2026-11-29', ?, '')",
                            ('plan-' + block, block, forecast))

    def log_hours(self, key, block, hours, day):
        self.db.execute("INSERT INTO work_logs VALUES (?, ?, ?, ?, 25, NULL, NULL, ?)",
                        (key, 'stage-' + block, day, hours, day))

    def inspect(self, key, block, day, verdict, recorded_at):
        self.db.execute("INSERT INTO erection_records VALUES (?, ?, 'D1', ?, ?, '', ?)",
                        (key, block, day, verdict, recorded_at))

    def read(self, routes=dashboard.REQUIRED_ROUTES):
        return dashboard.read(self.db, routes, as_of=date(2026, 11, 30))

    def test_aggregates_once_per_record_and_uses_latest_inspection(self):
        self.add_block('passed')
        self.add_block('rejected')
        self.add_block('due', forecast='2026-11-30')
        self.add_block('extra', planned=False)
        self.log_hours('log-1', 'passed', 8, '2026-11-29')
        self.log_hours('log-2', 'passed', 6, '2026-11-30')
        self.log_hours('future', 'passed', 99, '2026-12-01')
        self.inspect('01', 'passed', '2026-11-28', '불합격', '2026-11-28')
        self.inspect('02', 'passed', '2026-11-29', '합격', '2026-11-29')
        self.inspect('03', 'rejected', '2026-11-29', '합격', '2026-11-29')
        self.inspect('04', 'rejected', '2026-11-29', '불합격', '2026-11-29')
        self.inspect('05', 'due', '2026-12-01', '합격', '2026-12-01')
        self.inspect('06', 'extra', '2026-11-29', '합격', '2026-11-29')

        result = self.read()
        self.assertEqual(result['as_of'], '2026-11-30')
        first, empty = result['hulls']
        self.assertEqual(first, {'hull': 'H1', 'name': '실적 호선', 'planned_mh': 40, 'actual_mh': 14,
                                 'planned_blocks': 3, 'completed_blocks': 1, 'delayed_blocks': 1,
                                 'erection_progress_pct': 33.3})
        self.assertEqual(empty, {'hull': 'H2', 'name': '미등록 호선', 'planned_mh': 0, 'actual_mh': 0,
                                 'planned_blocks': 0, 'completed_blocks': 0, 'delayed_blocks': 0,
                                 'erection_progress_pct': None})

    def test_query_count_stays_one_with_more_blocks(self):
        self.add_block('first')

        def counted_read():
            statements = []
            self.db.set_trace_callback(statements.append)
            try:
                result = self.read()
            finally:
                self.db.set_trace_callback(None)
            return len(statements), result['hulls'][0]

        before_count, before = counted_read()
        for index in range(300):
            self.add_block(f'added-{index}')
        after_count, after = counted_read()
        self.assertEqual((before_count, after_count), (1, 1))
        self.assertEqual((before['planned_blocks'], after['planned_blocks']), (1, 301))
        self.assertEqual(after['planned_mh'], 3010)

    def test_every_required_permission_is_checked_before_reading(self):
        statements = []
        self.db.set_trace_callback(statements.append)
        try:
            for missing in dashboard.REQUIRED_ROUTES:
                with self.subTest(missing=missing), self.assertRaises(PermissionError):
                    self.read(dashboard.REQUIRED_ROUTES - {missing})
        finally:
            self.db.set_trace_callback(None)
        self.assertEqual(statements, [])


class HullBlocksTest(unittest.TestCase):
    ROUTES = dashboard.REQUIRED_ROUTES | {'block_geometry', 'block_details'}

    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(app.SCHEMA)
        self.db.execute("INSERT INTO hulls VALUES ('H1', '실적 호선')")
        self.db.execute("INSERT INTO locations VALUES ('D1', '도크', '도크')")
        self.db.execute("INSERT INTO centers VALUES ('C1', '센터', 8)")

    def add(self, block, forecast='2026-12-05', hours=0, verdict=None, geometry=True):
        self.db.execute("INSERT INTO blocks VALUES (?, 'H1', 'D1')", (block,))
        for stage, planned in (('소조립', 10), ('탑재', 20)):
            key = f'{block}-{stage}'
            self.db.execute("INSERT INTO block_stages VALUES (?, ?, ?, 'C1', ?, '2026-11-01', '2026-11-01', NULL)",
                            (key, block, stage, planned))
        if hours:
            self.db.execute("INSERT INTO work_logs VALUES (?, ?, '2026-11-29', ?, 60, NULL, NULL, '2026-11-29')",
                            ('log-' + block, f'{block}-소조립', hours))
            self.db.execute("INSERT INTO work_logs VALUES (?, ?, '2026-12-01', 99, 100, NULL, NULL, '2026-12-01')",
                            ('future-' + block, f'{block}-소조립'))
        if forecast:
            self.db.execute("INSERT INTO erection_plans VALUES (?, ?, 'D1', '2026-11-20', ?, '')",
                            ('plan-' + block, block, forecast))
        if verdict:
            self.db.execute("INSERT INTO erection_records VALUES (?, ?, 'D1', '2026-11-25', ?, '', '2026-11-25')",
                            ('rec-' + block, block, verdict))
        if geometry:
            self.db.execute("INSERT INTO block_geometry VALUES (?, 0, 10, -5, 5, 0, 3, 0, 0, 0, '추정', NULL)", (block,))
            self.db.execute("INSERT INTO block_details VALUES (?, '화물창', '대조립', 120, 'D-1')", (block,))

    def read(self, routes=ROUTES, hull='H1'):
        return dashboard.read_hull(self.db, routes, hull, as_of=date(2026, 11, 30))

    def test_status_stage_hours_and_order(self):
        self.add('done', forecast='2026-11-25', verdict='합격')
        self.add('late', forecast='2026-11-28', verdict='불합격')
        self.add('building', hours=7)
        self.add('planned', forecast='2026-12-10')
        self.add('unplanned', forecast=None, geometry=False)
        result = self.read()
        self.assertEqual((result['hull'], result['name'], result['geometry']), ('H1', '실적 호선', True))
        by_id = {block['block']: block for block in result['blocks']}
        self.assertEqual({key: block['status'] for key, block in by_id.items()},
                         {'done': 'done', 'late': 'late', 'building': 'building', 'planned': 'planned',
                          'unplanned': 'unplanned'})
        self.assertEqual([block['block'] for block in result['blocks']][:2], ['done', 'late'])
        building = by_id['building']
        self.assertEqual((building['planned_mh'], building['actual_mh']), (30, 7))
        self.assertEqual(building['stages'][0], {'stage': '소조립', 'planned_mh': 10, 'forecast': '2026-11-01',
                                                 'actual': None, 'actual_mh': 7, 'progress_pct': 60})
        self.assertEqual(by_id['done']['box'], [0, 10, -5, 5, 0, 3])
        self.assertEqual(by_id['done']['cog'], [0, 0, 0])
        self.assertEqual(by_id['done']['zone'], '화물창')
        self.assertNotIn('box', by_id['unplanned'])

    def test_geometry_and_details_need_their_own_read_rights(self):
        self.add('one')
        block = self.read(dashboard.REQUIRED_ROUTES)['blocks'][0]
        self.assertNotIn('box', block)
        self.assertNotIn('cog', block)
        self.assertNotIn('zone', block)
        self.assertFalse(self.read(dashboard.REQUIRED_ROUTES)['geometry'])

    def test_statement_count_does_not_grow_with_blocks(self):
        def count():
            statements = []
            self.db.set_trace_callback(statements.append)
            try:
                self.read()
            finally:
                self.db.set_trace_callback(None)
            return len(statements)
        self.add('first', hours=3)
        before = count()
        for index in range(120):
            self.add(f'b{index}', hours=2)
        self.assertEqual((before, count()), (3, 3))

    def test_rejects_missing_rights_and_unknown_hull(self):
        with self.assertRaises(PermissionError):
            self.read(dashboard.REQUIRED_ROUTES - {'erection_records'})
        for hull in ('', 'NOPE'):
            with self.subTest(hull=hull), self.assertRaises(ValueError):
                self.read(hull=hull)
