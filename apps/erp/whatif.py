"""Erection what-if: replay the erection schedule under disruptions and move only what has to move.

A scenario combines up to MAX_ITEMS disruptions:
  delay       block, days          the block is ready `days` later than its planned erection day (fabrication slip)
  crane_down  crane, start, end    the crane cannot lift on those days (breakdown, inspection)
  stop        start, end           no erection anywhere on those days (typhoon, yard-wide stop)

The baseline is the ERP erection schedule (resources.erection_schedule), so the what-if starts from exactly what the
"탑재 일정" menu shows. A block keeps its planned day and crane unless the scenario makes that slot impossible: its own
delay, a predecessor that now erects on or after its day, its crane stopped that day, or a yard stop. A moved block
takes the first day from its earliest feasible date on which a crane at its destination can lift it (capacity ≥ block
weight) and has a free window in the crane plan (no overlapping jobs, two shifts 07-23 h).

The blocks that have to move are replanned together: their crane slots are all released first and they are placed
again in erection order, so a delayed block can take the slot its own successor gives up (the real goliaths are booked
all day, and placing one block at a time would queue a whole chain behind the campaign). The set grows until a pass
forces no new block to move. Blocks are never pulled earlier and unaffected blocks keep their day and crane: the
result is the minimum-change replan a planner starts from, not an optimum. Nothing is written; the result is computed
from one read of the plan.
"""
from datetime import date, timedelta

import resources
import yardplan

MAX_ITEMS = 10
MAX_DELAY_DAYS = 120
MAX_SPAN_DAYS = 90
HORIZON_DAYS = 365          # a moved block that finds no slot within this many days is reported as unplaceable
DAY_START, DAY_END = 7, 7 + yardplan.SHIFT_HOURS   # two shifts, the crane plan's utilisation basis
DEFAULT_LIFT_HOURS = 2      # proposed (not yet crane-assigned) blocks: the crane plan's erection job length
DONE = '탑재 완료'
ROUTES = ('erection_schedule', 'crane_assignments')   # read permissions the what-if needs (it shows both)


def parse(query):
    """Scenario from query parameters (lists of strings, as parse_qs gives):
    delay=BLOCK:DAYS, crane_down=CRANE:YYYY-MM-DD:YYYY-MM-DD, stop=YYYY-MM-DD:YYYY-MM-DD, weekends=0|1."""
    def day(text, label):
        try:
            value = date.fromisoformat(text)
        except (TypeError, ValueError):
            value = None
        if value is None or value.isoformat() != text:
            raise ValueError(f'{label} 날짜는 YYYY-MM-DD 형식이어야 합니다.')
        return value

    def span(start, end, label):
        first, last = day(start, label), day(end, label)
        if last < first:
            raise ValueError(f'{label} 종료일은 시작일 이후여야 합니다.')
        if (last - first).days + 1 > MAX_SPAN_DAYS:
            raise ValueError(f'{label} 기간은 {MAX_SPAN_DAYS}일 이하로 지정하세요.')
        return first.isoformat(), last.isoformat()

    unknown = set(query) - {'delay', 'crane_down', 'stop', 'weekends'}
    if unknown:
        raise ValueError(f'알 수 없는 조건입니다: {", ".join(sorted(unknown))}')
    delays, downs, stops = {}, [], []
    for text in query.get('delay', []):
        block, sep, days = text.rpartition(':')
        if not sep or not block or not days.lstrip('-').isdigit():
            raise ValueError('블록 지연은 블록:일수 형식으로 지정하세요 (예: SN2052-231C1:5).')
        days = int(days)
        if not 1 <= days <= MAX_DELAY_DAYS:
            raise ValueError(f'지연 일수는 1~{MAX_DELAY_DAYS}일로 지정하세요.')
        if block in delays:
            raise ValueError(f'{block} 지연이 두 번 지정되었습니다.')
        delays[block] = days
    for text in query.get('crane_down', []):
        parts = text.split(':')
        if len(parts) != 3 or not parts[0]:
            raise ValueError('크레인 정지는 크레인:시작일:종료일 형식으로 지정하세요.')
        downs.append((parts[0], *span(parts[1], parts[2], '크레인 정지')))
    for text in query.get('stop', []):
        parts = text.split(':')
        if len(parts) != 2:
            raise ValueError('작업 중지는 시작일:종료일 형식으로 지정하세요.')
        stops.append(span(parts[0], parts[1], '작업 중지'))
    if not (delays or downs or stops):
        raise ValueError('블록 지연, 크레인 정지, 작업 중지 중 하나 이상을 지정하세요.')
    if len(delays) + len(downs) + len(stops) > MAX_ITEMS:
        raise ValueError(f'한 번에 {MAX_ITEMS}개까지 지정할 수 있습니다.')
    weekends = query.get('weekends', ['1'])[-1]
    if weekends not in ('0', '1'):
        raise ValueError('weekends는 0 또는 1이어야 합니다.')
    return {'delays': sorted(delays.items()), 'crane_down': sorted(set(downs)), 'stops': sorted(set(stops)),
            'weekends': weekends == '1'}


def load(db):
    """Everything a scenario needs, read once (the SQL count does not depend on the number of blocks)."""
    baseline = resources.erection_schedule(db)
    jobs = [dict(row) for row in db.execute('''SELECT id, equipment, hull, block, crane_work, work_day, start_hour, hours
        FROM crane_assignments ORDER BY work_day, equipment, start_hour, id''')]
    links = {}
    for row in db.execute('SELECT predecessor_block, successor_block FROM erection_links'):
        links.setdefault(row['successor_block'], set()).add(row['predecessor_block'])
    lifting = {row['equipment']: dict(row) for row in db.execute('SELECT * FROM equipment_specs')
               if row['equipment_type'] in resources.LIFTING}
    locations = {row['id']: dict(row) for row in db.execute('SELECT id, name, kind FROM locations')}
    launches = {}
    for row in db.execute("SELECT hull, forecast, actual FROM hull_milestones WHERE milestone='진수' ORDER BY id"):
        launches[row['hull']] = {'forecast': row['forecast'], 'actual': row['actual']}
    return {'baseline': baseline, 'jobs': jobs, 'links': links, 'cranes': resources.cranes(db), 'lifting': lifting,
            'locations': locations, 'launches': launches, 'holidays': resources.holidays(db),
            'booked_on': resources.booking_check(db)}


def fmt(day):
    """12/08 style for explanations."""
    return f'{day.month}/{day.day:02d}' if day else '-'


class Board:
    """Crane plan per (crane, day): [start, end, owner] jobs, with the free-window search the crane plan's no-overlap
    rule implies."""

    def __init__(self, jobs):
        self.slots = {}
        for job in jobs:
            self.add(job['equipment'], job['work_day'], job['start_hour'], job['hours'], job['id'])

    def add(self, crane, day, start, hours, owner):
        self.slots.setdefault((crane, day), []).append((start, start + hours, owner))

    def remove(self, crane, day, owner):
        jobs = self.slots.get((crane, day), [])
        self.slots[(crane, day)] = [job for job in jobs if job[2] != owner]

    def window(self, crane, day, hours, prefer=None):
        """First start hour with `hours` free on that crane and day. `prefer` (the block's own start in the crane plan)
        is tried first and may lie outside the two-shift window, as the plan itself allowed it; new times stay inside."""
        jobs = self.slots.get((crane, day), [])

        def free(start):
            return all(end <= start or start + hours <= begin for begin, end, _ in jobs)
        if prefer is not None and 0 <= prefer and prefer + hours <= 24 and free(prefer):
            return prefer
        for start in range(DAY_START, DAY_END - hours + 1):
            if free(start):
                return start
        return None

    def taker(self, crane, day, start, hours):
        """The moved block now holding (part of) a crane window."""
        if start is None:
            return None
        for begin, end, owner in self.slots.get((crane, day), []):
            if owner.startswith('moved:') and begin < start + hours and start < end:
                return owner[len('moved:'):]
        return None


def simulate(data, scenario):
    """Baseline vs scenario for every planned block, with the reason each moved block moved."""
    base = {row['block']: row for row in data['baseline']}
    order = [row['block'] for row in data['baseline']]
    lifting, cranes = data['lifting'], data['cranes']
    delays = dict(scenario['delays'])
    for block, _ in scenario['delays']:
        row = base.get(block)
        if not row:
            raise ValueError(f'탑재 계획이 없는 블록입니다: {block}')
        if row['planning_status'] == DONE:
            raise ValueError(f'이미 탑재를 마친 블록은 지연을 가정할 수 없습니다: {block}')
        if not row['scheduled_day']:
            raise ValueError(f'기준 탑재일이 없는 블록입니다: {block} ({row["planning_status"]})')
    for crane, _, _ in scenario['crane_down']:
        if crane not in lifting:
            raise ValueError(f'등록된 인양 크레인이 아닙니다: {crane}')
    down = {}
    for crane, start, end in scenario['crane_down']:
        down.setdefault(crane, []).append((start, end))
    stops = scenario['stops']

    def stopped(day):
        return any(start <= day <= end for start, end in stops)

    def crane_off(crane, day):
        return any(start <= day <= end for start, end in down.get(crane, ()))

    def workday(day):
        return day.isoformat() not in data['holidays'] and (scenario['weekends'] or day.weekday() < 5)

    # Who holds which crane window in the baseline: the crane plan's job for assigned blocks, a provisional
    # DEFAULT_LIFT_HOURS job for blocks the ERP only proposed a day and crane for.
    board = Board(data['jobs'])
    assigned = {}
    for job in data['jobs']:
        if job['block'] and job['crane_work'] == '블록 탑재':
            assigned[(job['block'], job['equipment'], job['work_day'])] = job
    slot = {}
    for block in order:
        row = base[block]
        if row['planning_status'] == DONE or not row['scheduled_day'] or not row['crane']:
            continue
        job = assigned.get((block, row['crane'], row['scheduled_day']))
        if job:
            slot[block] = {'owner': job['id'], 'start': job['start_hour'], 'hours': job['hours']}
        else:
            start = board.window(row['crane'], row['scheduled_day'], DEFAULT_LIFT_HOURS)
            slot[block] = {'owner': 'proposal:' + block, 'start': start, 'hours': DEFAULT_LIFT_HOURS}
            if start is not None:
                board.add(row['crane'], row['scheduled_day'], start, DEFAULT_LIFT_HOURS, 'proposal:' + block)

    def run_pass(opened):
        """One replan in which the slots of every block in `opened` are released before anything is placed, so moved
        blocks can take each other's crane time. Returns the result and the blocks that had to move but were not
        opened (the next pass opens them too)."""
        board = Board(data['jobs'])
        for block, held in slot.items():
            if held['owner'].startswith('proposal:') and held['start'] is not None:
                board.add(base[block]['crane'], base[block]['scheduled_day'], held['start'], held['hours'], held['owner'])
        for block in opened:
            release(board, base[block], slot.get(block))
        result, newly = {}, set()
        for block in order:
            row = base[block]
            old = date.fromisoformat(row['scheduled_day']) if row['scheduled_day'] else None
            held = slot.get(block, {})
            item = {'block': block, 'hull': row['hull'], 'destination': row['destination'], 'weight_t': row['weight_t'],
                    'baseline_day': row['scheduled_day'], 'baseline_crane': row['crane'], 'day': row['scheduled_day'],
                    'crane': row['crane'], 'start_hour': held.get('start'), 'baseline_status': row['planning_status'],
                    'change': 'kept', 'shift_days': 0, 'causes': [], 'waits': {}, 'via': None, 'root': None}
            result[block] = item
            if row['planning_status'] == DONE or old is None:
                continue
            preds = sorted(data['links'].get(block, ()))
            stuck = [p for p in preds if p in result and result[p]['change'] == 'unplaceable']
            if stuck:
                item.update(change='unplaceable', day=None, crane=None, start_hour=None, via=stuck[0],
                            root=result[stuck[0]]['root'])
                item['causes'].append({'kind': 'predecessor_unplaceable', 'block': stuck[0]})
                if block not in opened:
                    newly.add(block)
                    release(board, row, held)
                continue
            earliest, causes, via, roots = old, [], None, []
            if block in delays:
                earliest = old + timedelta(days=delays[block])
                causes.append({'kind': 'delay', 'days': delays[block], 'ready': earliest.isoformat()})
                roots.append(f'{block} 지연 {delays[block]}일')
            pushed = old
            for p in preds:
                moved = result.get(p)
                if not moved or not moved['day'] or moved['change'] == 'kept':
                    continue
                after = date.fromisoformat(moved['day']) + timedelta(days=1)
                if after > old:
                    causes.append({'kind': 'predecessor', 'block': p, 'day': moved['day']})
                    if after > pushed:
                        via, pushed = p, after
            earliest = max(earliest, pushed)
            if row['crane'] and crane_off(row['crane'], old.isoformat()):
                causes.append({'kind': 'crane_down', 'crane': row['crane']})
                roots.append(f'{row["crane"]} 정지')
            if stopped(old.isoformat()):
                causes.append({'kind': 'stop'})
                roots.append('야드 작업 중지')
            if not causes:
                if block not in opened:
                    continue
                # Opened in an earlier pass but nothing forces it any more: take its own slot back if still free.
                if held.get('start') is not None and board.window(row['crane'], row['scheduled_day'], held['hours'],
                                                                  held['start']) == held['start']:
                    board.add(row['crane'], row['scheduled_day'], held['start'], held['hours'], held['owner'])
                    continue
                taker = board.taker(row['crane'], row['scheduled_day'], held.get('start'), held.get('hours'))
                causes.append({'kind': 'slot_taken', 'block': taker})
                via = taker
                item['root'] = result[taker]['root'] if taker in result else None
            else:
                # The disruption this block traces back to: whichever bound it later, its own delay or the
                # predecessor that pushed it (and so that predecessor's disruption); a crane or yard stop otherwise.
                ready = old + timedelta(days=delays[block]) if block in delays else None
                item['root'] = result[via]['root'] if via and (ready is None or pushed > ready) else roots[0]
                if block not in opened:
                    newly.add(block)
                    release(board, row, held)
            # Every predecessor (moved or not) bounds the new day, as in the ERP proposal rule: the day after it erects.
            for p in preds:
                if p in result and result[p]['day']:
                    earliest = max(earliest, date.fromisoformat(result[p]['day']) + timedelta(days=1))
            hours = held.get('hours') or DEFAULT_LIFT_HOURS
            options = [crane for capacity, crane in cranes.get(row['destination'], [])
                       if row['weight_t'] is not None and capacity >= row['weight_t']]
            if row['crane']:
                options = [row['crane']] + [crane for crane in options if crane != row['crane']]
            waits = {'calendar': 0, 'stop': 0, 'crane_down': 0, 'capacity': 0}
            day, placed = earliest, None
            for _ in range(HORIZON_DAYS):
                iso = day.isoformat()
                if not workday(day):
                    waits['calendar'] += 1
                elif stopped(iso):
                    waits['stop'] += 1
                else:
                    usable = [crane for crane in options if not crane_off(crane, iso)]
                    for crane in usable:
                        start = board.window(crane, iso, hours, held.get('start') if crane == row['crane'] else None)
                        if start is not None:
                            placed = (crane, iso, start)
                            break
                    if placed:
                        break
                    waits['crane_down' if not usable else 'capacity'] += 1
                day += timedelta(days=1)
            item['causes'] = causes
            item['waits'] = {key: value for key, value in waits.items() if value}
            item['via'] = via
            item['earliest'] = earliest.isoformat()
            if not placed:
                item.update(change='unplaceable', day=None, crane=None, start_hour=None)
            else:
                crane, iso, start = placed
                board.add(crane, iso, start, hours, 'moved:' + block)
                shift = (date.fromisoformat(iso) - old).days
                item.update(day=iso, crane=crane, start_hour=start, shift_days=shift,
                            change='moved' if shift else 'crane_changed' if crane != row['crane'] else 'kept')
        return result, newly

    # Open every block that has to move, then replan them together; repeat while the replan forces new blocks to
    # move. The opened set only grows, so this ends (in practice after two or three passes).
    opened = set()
    while True:
        result, newly = run_pass(opened)
        if not newly:
            return result
        opened |= newly


def release(board, row, held):
    if held and row['crane'] and held['start'] is not None:
        board.remove(row['crane'], row['scheduled_day'], held['owner'])


def explain(item, scenario):
    """One Korean sentence per moved block: why it moved and what decided the new day."""
    parts = []
    for cause in item['causes']:
        if cause['kind'] == 'delay':
            parts.append(f'블록 준비가 {cause["days"]}일 늦어져 {fmt(date.fromisoformat(cause["ready"]))}부터 탑재 가능')
        elif cause['kind'] == 'predecessor':
            parts.append(f'선행 블록 {cause["block"]} 탑재({fmt(date.fromisoformat(cause["day"]))}) 다음 날부터 가능')
        elif cause['kind'] == 'predecessor_unplaceable':
            parts.append(f'선행 블록 {cause["block"]} 탑재일 미정으로 보류')
        elif cause['kind'] == 'crane_down':
            spans = [f'{fmt(date.fromisoformat(s))}~{fmt(date.fromisoformat(e))}' for c, s, e in scenario['crane_down']
                     if c == cause['crane']]
            parts.append(f'배정 크레인 {cause["crane"]} 정지({", ".join(spans)})')
        elif cause['kind'] == 'stop':
            parts.append('계획일이 야드 작업 중지일')
        elif cause['kind'] == 'slot_taken':
            parts.append(f'원래 크레인 시간에 먼저 밀린 블록 {cause["block"]} 배정' if cause['block']
                         else '원래 크레인 시간이 다른 작업에 배정됨')
    waits = item.get('waits', {})
    if waits.get('crane_down'):
        parts.append(f'이 블록을 들 수 있는 크레인이 정지 중이라 {waits["crane_down"]}일 대기')
    if waits.get('stop'):
        parts.append(f'작업 중지일 {waits["stop"]}일 건너뜀')
    if waits.get('calendar'):
        parts.append(f'주말·휴일 {waits["calendar"]}일 건너뜀')
    if waits.get('capacity'):
        parts.append(f'크레인 작업 시간이 꽉 차서 {waits["capacity"]}일 대기')
    if item['change'] == 'unplaceable' and not any(c['kind'] == 'predecessor_unplaceable' for c in item['causes']):
        parts.append(f'{HORIZON_DAYS}일 안에 탑재 가능한 크레인 시간을 찾지 못함')
    if item['crane'] and item['baseline_crane'] and item['crane'] != item['baseline_crane']:
        parts.append(f'크레인 {item["baseline_crane"]} → {item["crane"]}')
    if item.get('dock_issue'):
        parts.append(item['dock_issue'])
    return ' · '.join(parts)


def run(data, scenario):
    """API document: summary, per-hull launch impact, every changed block (with explanation) and displaced crane work."""
    result = simulate(data, scenario)
    locations = data['locations']
    changed = []
    for item in result.values():
        if item['change'] == 'kept' or (item['baseline_status'] == DONE):
            continue
        dest = locations.get(item['destination'], {})
        if item['day'] and dest.get('kind') == '도크':
            before = data['booked_on'](item['destination'], item['hull'], item['baseline_day'])
            after = data['booked_on'](item['destination'], item['hull'], item['day'])
            if before and not after:
                item['dock_issue'] = f'{dest.get("name") or item["destination"]} 점유 예약 기간을 넘김 → 예약 연장 필요'
        item['explanation'] = explain(item, scenario)
        changed.append(item)
    changed.sort(key=lambda item: (item['change'] != 'unplaceable', -(item['shift_days'] or 0),
                                   item['baseline_day'] or '', item['block']))
    # Chain from the disruption to each block: root → … → block, following the predecessor that pushed it.
    for item in changed:
        chain, current, seen = [item['block']], item, {item['block']}
        while current.get('via') and current['via'] in result and current['via'] not in seen and len(chain) < 50:
            current = result[current['via']]
            chain.append(current['block'])
            seen.add(current['block'])
        item['chain'] = list(reversed(chain))

    hulls = {}
    for item in result.values():
        hull = hulls.setdefault(item['hull'], {'hull': item['hull'], 'blocks': 0, 'changed': 0, 'unplaceable': 0,
                                              'last_before': None, 'last_after': None})
        hull['blocks'] += 1
        if item['baseline_day']:
            hull['last_before'] = max(hull['last_before'] or '', item['baseline_day'])
        if item['day']:
            hull['last_after'] = max(hull['last_after'] or '', item['day'])
        if item['change'] != 'kept':
            hull['changed'] += 1
        if item['change'] == 'unplaceable':
            hull['unplaceable'] += 1
    impact = []
    for hull in hulls.values():
        if not hull['changed']:
            continue
        launch = data['launches'].get(hull['hull'], {})
        target = None if launch.get('actual') else launch.get('forecast')
        before, after = hull['last_before'], hull['last_after']
        margin = lambda last: (date.fromisoformat(target) - date.fromisoformat(last)).days if target and last else None
        hull.update(launch_day=target, launched=launch.get('actual'), margin_before=margin(before),
                    margin_after=margin(after),
                    shift_days=(date.fromisoformat(after) - date.fromisoformat(before)).days if before and after else None)
        # The dock is flooded on launch day, so every block must be erected the day before at the latest: a margin of
        # 0 days already means the launch has to move.
        before_margin, after_margin = hull['margin_before'], hull['margin_after']
        if hull['unplaceable']:
            hull['risk'] = '탑재일 미정 블록 있음'
        elif after_margin is not None and after_margin <= 0 and (before_margin is None or before_margin > 0):
            hull['risk'] = '진수 지연 위험'
        elif after_margin is not None and after_margin <= 0:
            hull['risk'] = '진수 지연 위험 (기준 일정부터 여유 없음)' if after_margin < before_margin else '기준 일정부터 진수 여유 없음'
        elif hull['shift_days']:
            hull['risk'] = '진수 여유 감소' if target else '마지막 탑재일 변경'
        else:
            hull['risk'] = '마지막 탑재일 영향 없음'
        hull['launch_risk'] = hull['risk'].startswith('진수 지연 위험') or bool(hull['unplaceable'])
        impact.append(hull)
    impact.sort(key=lambda hull: (hull['margin_after'] if hull['margin_after'] is not None else 10 ** 6, hull['hull']))

    displaced = []
    for job in data['jobs']:
        if job['crane_work'] == '블록 탑재':
            continue
        for crane, start, end in scenario['crane_down']:
            if job['equipment'] == crane and start <= job['work_day'] <= end:
                displaced.append({key: job[key] for key in ('id', 'equipment', 'hull', 'crane_work', 'work_day',
                                                             'start_hour', 'hours')})
    roots = {}
    for item in changed:
        if item['root']:
            roots[item['root']] = roots.get(item['root'], 0) + 1
    moved = [item for item in changed if item['change'] == 'moved']
    summary = {
        'changed_blocks': len(changed), 'moved_blocks': len(moved),
        'crane_changed_blocks': sum(item['change'] == 'crane_changed' for item in changed),
        'unplaceable_blocks': sum(item['change'] == 'unplaceable' for item in changed),
        'max_shift_days': max((item['shift_days'] for item in moved), default=0),
        'total_shift_days': sum(item['shift_days'] for item in moved),
        'hulls_affected': len(impact),
        'launch_risks': sum(hull['launch_risk'] for hull in impact),
        'dock_overruns': sum(bool(item.get('dock_issue')) for item in changed),
        'displaced_crane_jobs': len(displaced),
        'roots': [{'cause': cause, 'blocks': count} for cause, count in sorted(roots.items(), key=lambda kv: (-kv[1], kv[0]))],
    }
    return {
        'scenario': {'delays': [{'block': b, 'days': d} for b, d in scenario['delays']],
                     'crane_down': [{'crane': c, 'start': s, 'end': e} for c, s, e in scenario['crane_down']],
                     'stops': [{'start': s, 'end': e} for s, e in scenario['stops']], 'weekends': scenario['weekends']},
        'summary': summary, 'hulls': impact,
        'changes': [{key: item.get(key) for key in (
            'block', 'hull', 'destination', 'weight_t', 'change', 'baseline_day', 'day', 'shift_days', 'baseline_crane',
            'crane', 'start_hour', 'earliest', 'causes', 'waits', 'via', 'root', 'chain', 'dock_issue', 'explanation')}
            for item in changed],
        'displaced_crane_jobs': displaced,
        'assumptions': [
            '기준 일정은 ERP 탑재 일정 메뉴와 같은 계산 결과입니다.',
            '영향받지 않는 블록은 날짜와 크레인을 그대로 두고, 앞당기거나 빈 자리를 채우지 않습니다.',
            '밀린 블록은 선행 블록 탑재 다음 날 이후, 목적지에서 블록 중량을 들 수 있고 그날 작업이 겹치지 않는 '
            f'크레인({DAY_START:02d}~{DAY_END:02d}시, 2교대)의 첫 빈 시간에 다시 배정합니다.',
            '주말 작업을 허용하지 않으면 다시 배정하는 블록만 주말을 건너뜁니다. 등록된 휴일은 항상 건너뜁니다.',
            '크레인 정지 기간의 의장품·안벽 인양 작업은 다시 배정하지 않고 목록으로만 보여 줍니다.',
        ],
    }
