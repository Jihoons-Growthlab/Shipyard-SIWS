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
