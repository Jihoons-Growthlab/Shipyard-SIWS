"""Erection what-if engine on a small yard whose every expected day can be worked out by hand.

Dock D1 has a 600 t goliath (GC) and a 50 t jib (JIB). Chain B1 → B2 → B3 (100 t, 100 t, 40 t) and an independent
B4 (100 t) are crane-assigned on GC at 07:00 for two hours on Mon 1 → Thu 4 March 2027.
"""
import sqlite3
import unittest

import app
import resources
import whatif

MON, TUE, WED, THU, FRI, SAT, SUN = (f'2027-03-0{n}' for n in range(1, 8))
NEXT_MON = '2027-03-08'


def scenario(**query):
    return whatif.parse({key: value if isinstance(value, list) else [value] for key, value in query.items()})


class WhatIfTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript(app.SCHEMA)
        add = self.add
        add('hulls', id='H1', name='시험 호선')
        add('locations', id='D1', name='1도크', kind='도크')
        for crane, kind, capacity in (('GC', '골리앗 크레인', 600), ('JIB', '지브 크레인', 50)):
            add('equipment', id=crane, name=crane)
            add('equipment_specs', equipment=crane, equipment_type=kind, capacity_t=capacity, station='D1')
        for n, (block, weight, day) in enumerate((('B1', 100, MON), ('B2', 100, TUE), ('B3', 40, WED), ('B4', 100, THU))):
            add('blocks', id=block, hull='H1')
            add('block_details', block=block, zone='선체', assembly='대조립', weight_t=weight, drawing='D')
            add('erection_plans', id=f'EP{n}', block=block, destination='D1', baseline=day, forecast=day, reason='')
            self.job(f'CA{n}', 'GC', day, 7, 2, block=block)
        add('erection_links', id='L1', predecessor_block='B1', successor_block='B2')
        add('erection_links', id='L2', predecessor_block='B2', successor_block='B3')
        add('dock_bookings', id='DKB1', dock='D1', hull='H1', start_day='2027-02-01', end_day='2027-03-31', reason='')

    def add(self, table, **values):
        self.db.execute(f'INSERT INTO {table} ({",".join(values)}) VALUES ({",".join("?" * len(values))})',
                        tuple(values.values()))

    def job(self, key, crane, day, start, hours, block=None, work='블록 탑재'):
        self.add('crane_assignments', id=key, equipment=crane, hull='H1', block=block, crane_work=work,
                 work_area='D1', work_day=day, start_hour=start, hours=hours, lift_t=10)

    def run_scenario(self, **query):
        return whatif.run(whatif.load(self.db), scenario(**query))

    def changes(self, **query):
        return {item['block']: item for item in self.run_scenario(**query)['changes']}

    def test_no_disruption_reproduces_the_erp_schedule(self):
        data = whatif.load(self.db)
        result = whatif.simulate(data, {'delays': [], 'crane_down': [], 'stops': [], 'weekends': True})
        erp = {row['block']: row for row in resources.erection_schedule(self.db)}
        self.assertEqual({b: (r['day'], r['crane'], r['change']) for b, r in result.items()},
                         {b: (r['scheduled_day'], r['crane'], 'kept') for b, r in erp.items()})

    def test_delay_moves_the_block_and_its_successors_only(self):
        result = self.run_scenario(delay='B1:2')
        moved = {item['block']: item for item in result['changes']}
        self.assertEqual(set(moved), {'B1', 'B2', 'B3'})        # B4 has no link to the chain: untouched
        self.assertEqual(moved['B1']['day'], WED)
        # B2 must follow B1 by a day; Thursday 07:00 is B4's, so it takes the next free window on GC.
        self.assertEqual((moved['B2']['day'], moved['B2']['crane'], moved['B2']['start_hour']), (THU, 'GC', 9))
        self.assertEqual((moved['B3']['day'], moved['B3']['crane'], moved['B3']['start_hour']), (FRI, 'GC', 7))
        self.assertEqual(moved['B3']['chain'], ['B1', 'B2', 'B3'])
        self.assertEqual({item['root'] for item in moved.values()}, {'B1 지연 2일'})
        self.assertIn('선행 블록 B2 탑재(3/04) 다음 날부터 가능', moved['B3']['explanation'])
        self.assertEqual(result['summary']['max_shift_days'], 2)
        self.assertEqual(result['summary']['roots'], [{'cause': 'B1 지연 2일', 'blocks': 3}])

    def test_a_delay_absorbed_by_slack_stops_propagating(self):
        self.db.execute("UPDATE crane_assignments SET work_day=? WHERE block='B3'", (FRI,))
        moved = self.changes(delay='B1:1')
        # B2 → Wednesday still leaves B3 (now Friday) a day of slack: B3 keeps its slot.
        self.assertEqual(moved['B2']['day'], WED)
        self.assertNotIn('B3', moved)

    def test_full_crane_makes_the_block_wait_and_says_so(self):
        self.job('OUT1', 'GC', THU, 9, 14, work='의장품 인양')   # GC busy Thursday 07-23 (B4 + outfitting)
        moved = self.changes(delay='B1:2')
        # B2 (100 t) cannot go on the 50 t jib, so it waits for GC on Friday; B3 follows on Saturday (weekend work on).
        self.assertEqual((moved['B2']['day'], moved['B2']['crane']), (FRI, 'GC'))
        self.assertEqual(moved['B2']['waits'], {'capacity': 1})
        self.assertIn('크레인 작업 시간이 꽉 차서 1일 대기', moved['B2']['explanation'])
        self.assertEqual(moved['B3']['day'], SAT)

    def test_crane_down_moves_light_blocks_to_another_crane_and_heavy_ones_later(self):
        result = self.changes(crane_down='GC:2027-03-03:2027-03-03')
        # B3 (40 t) fits the jib on the same day: crane changed, no delay.
        self.assertEqual((result['B3']['change'], result['B3']['day'], result['B3']['crane']), ('crane_changed', WED, 'JIB'))
        self.assertEqual(result['B3']['shift_days'], 0)
        self.assertEqual(set(result), {'B3'})
        heavy = self.changes(crane_down='GC:2027-03-02:2027-03-02')
        # B2 (100 t) has only GC: it waits one day. B3 has to follow B2 anyway, so its Wednesday 07:00 slot is
        # released first and B2 takes it; B3 goes on Thursday 09:00 next to B4.
        self.assertEqual((heavy['B2']['day'], heavy['B2']['start_hour']), (WED, 7))
        self.assertEqual(heavy['B2']['waits'], {'crane_down': 1})
        self.assertEqual((heavy['B3']['day'], heavy['B3']['start_hour']), (THU, 9))
        self.assertEqual(heavy['B3']['root'], 'GC 정지')

    def test_moved_blocks_reuse_the_crane_time_their_successors_release(self):
        # GC is fully booked (07-23) every day from Wednesday to Sunday apart from the chain's own slots, like the
        # real yard's goliaths. Delaying B1 must not queue B2 and B3 behind the whole campaign: they take each other's
        # released slots and the chain slips by the delay only.
        for n, day in enumerate((WED, THU, FRI, SAT, SUN)):
            self.job(f'FULL{n}', 'GC', day, 9, 14, work='의장품 인양')
        self.db.execute("UPDATE crane_assignments SET work_day=?, start_hour=7 WHERE block='B4'", (SAT,))
        moved = self.changes(delay='B1:1')
        self.assertEqual({b: (m['day'], m['start_hour']) for b, m in moved.items()},
                         {'B1': (TUE, 7), 'B2': (WED, 7), 'B3': (THU, 7)})
        self.assertEqual(self.run_scenario(delay='B1:1')['summary']['max_shift_days'], 1)

    def test_crane_windows(self):
        board = whatif.Board([{'equipment': 'GC', 'work_day': MON, 'start_hour': 7, 'hours': 2, 'id': 'J1'},
                              {'equipment': 'GC', 'work_day': MON, 'start_hour': 10, 'hours': 12, 'id': 'J2'}])
        self.assertIsNone(board.window('GC', MON, 2))              # 09-10 is the only gap inside 07-23
        self.assertEqual(board.window('GC', MON, 1), 9)
        self.assertEqual(board.window('GC', MON, 2, prefer=5), 5)   # its own 05:00 slot from the crane plan is kept
        self.assertIsNone(board.window('GC', MON, 2, prefer=8))
        self.assertEqual(board.window('GC', TUE, 2), 7)

    def test_yard_stop_and_weekend_rule(self):
        moved = self.changes(stop='2027-03-04:2027-03-05')
        self.assertEqual(moved['B4']['day'], SAT)
        moved = self.changes(stop='2027-03-04:2027-03-05', weekends='0')
        self.assertEqual(moved['B4']['day'], NEXT_MON)
        self.assertEqual(moved['B4']['waits'], {'stop': 2, 'calendar': 2})     # Thu-Fri stopped, Sat-Sun off
        self.add('holidays', holiday=NEXT_MON, name='시험 휴일')
        self.assertEqual(self.changes(stop='2027-03-04:2027-03-05', weekends='0')['B4']['day'], '2027-03-09')

    def test_launch_margin_and_dock_booking(self):
        self.add('hull_milestones', id='MS1', hull='H1', milestone='진수', baseline=SAT, forecast=SAT, reason='')
        self.db.execute("UPDATE dock_bookings SET end_day=? WHERE id='DKB1'", (THU,))
        result = self.run_scenario(delay='B1:2')
        hull = result['hulls'][0]
        self.assertEqual((hull['last_before'], hull['last_after'], hull['margin_before'], hull['margin_after']),
                         (THU, FRI, 2, 1))
        self.assertEqual((hull['risk'], hull['launch_risk']), ('진수 여유 감소', False))
        moved = {item['block']: item for item in result['changes']}
        self.assertIn('예약 연장 필요', moved['B3']['dock_issue'])        # Friday is past the booking
        self.assertIsNone(moved['B2']['dock_issue'])
        self.assertEqual(result['summary']['dock_overruns'], 1)
        # The last block on launch day itself (margin 0) is already too late: the dock is flooded that day.
        late = self.run_scenario(delay='B1:3')
        self.assertEqual(late['hulls'][0]['margin_after'], 0)
        self.assertEqual((late['hulls'][0]['risk'], late['hulls'][0]['launch_risk']), ('진수 지연 위험', True))
        self.assertEqual(late['summary']['launch_risks'], 1)
        # A plan that already had no margin is reported as such, and as a risk once the scenario makes it worse.
        self.db.execute("UPDATE hull_milestones SET forecast=? WHERE id='MS1'", (THU,))
        self.assertEqual(self.run_scenario(delay='B1:2')['hulls'][0]['risk'], '진수 지연 위험 (기준 일정부터 여유 없음)')

    def test_no_slot_within_the_horizon_holds_the_successors(self):
        self.addCleanup(setattr, whatif, 'HORIZON_DAYS', whatif.HORIZON_DAYS)
        whatif.HORIZON_DAYS = 3
        moved = self.changes(crane_down='GC:2027-03-02:2027-03-20')
        self.assertEqual(moved['B2']['change'], 'unplaceable')
        self.assertIsNone(moved['B2']['day'])
        self.assertEqual(moved['B3']['change'], 'unplaceable')          # B3 cannot go before an undated B2
        self.assertEqual(moved['B3']['via'], 'B2')
        self.assertIn('탑재일 미정으로 보류', moved['B3']['explanation'])

    def test_displaced_crane_work_is_listed_not_replanned(self):
        self.job('OUT2', 'JIB', TUE, 10, 3, work='의장품 인양')
        result = self.run_scenario(crane_down='JIB:2027-03-01:2027-03-02')
        self.assertEqual([job['id'] for job in result['displaced_crane_jobs']], ['OUT2'])
        self.assertEqual(result['changes'], [])

    def test_invalid_scenarios(self):
        bad = [({}, '하나 이상'), ({'delay': ['B1']}, '블록:일수'), ({'delay': ['B1:0']}, '1~120'),
               ({'delay': ['B1:2', 'B1:3']}, '두 번'), ({'crane_down': ['GC:2027-03-05:2027-03-01']}, '종료일'),
               ({'stop': ['2027-3-1:2027-03-02']}, 'YYYY-MM-DD'), ({'stop': ['2027-01-01:2027-12-31']}, '90일'),
               ({'delay': ['B1:1'], 'weekends': ['yes']}, 'weekends'), ({'when': ['x']}, '알 수 없는'),
               ({'delay': [f'B{n}:1' for n in range(11)]}, '10개')]
        for query, message in bad:
            with self.subTest(query=query), self.assertRaisesRegex(ValueError, message):
                whatif.parse(query)
        data = whatif.load(self.db)
        for query, message in (({'delay': ['NOPE:1']}, '탑재 계획이 없는'), ({'crane_down': ['TRUCK:2027-03-01:2027-03-01']}, '인양 크레인')):
            with self.subTest(query=query), self.assertRaisesRegex(ValueError, message):
                whatif.run(data, whatif.parse(query))
        self.add('erection_records', id='ER1', block='B1', dock='D1', erect_day=MON, inspection='합격', evidence='검사',
                 recorded_at='2027-03-01T10:00:00')
        with self.assertRaisesRegex(ValueError, '이미 탑재를 마친'):
            whatif.run(whatif.load(self.db), scenario(delay='B1:1'))

    def test_sql_count_does_not_grow_with_blocks(self):
        def statements():
            sql = []
            self.db.set_trace_callback(sql.append)
            whatif.load(self.db)
            self.db.set_trace_callback(None)
            return len(sql)
        before = statements()
        for n in range(5, 10):
            self.add('blocks', id=f'B{n}', hull='H1')
            self.add('erection_plans', id=f'EP{n}', block=f'B{n}', destination='D1', baseline=FRI, forecast=FRI, reason='')
            self.job(f'CA{n}', 'GC', FRI, 7 + 2 * (n - 5), 2, block=f'B{n}')
        self.assertEqual(statements(), before)


if __name__ == '__main__':
    unittest.main()
