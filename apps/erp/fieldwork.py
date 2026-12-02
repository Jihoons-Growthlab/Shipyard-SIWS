"""Subcontractor work: which company does which work order, confirmed work-order changes, the company's
acknowledgement and its reply (done with man-hours, or delayed with a reason), the production manager's review,
and the data scope of subcontractor accounts.

Flow (docs/handoffs/production-subcontractor-flow.md):
  production manager confirms a change (order_changes: before → after day, reason, what-if scenario as evidence)
  → the assigned company acknowledges it (order_acks) → reports done + man-hours or a delay (order_reports)
  → the manager reviews it (order_report_reviews); approving a completion registers the production result through
  the existing `results` action, so the existing inspection, predecessor and material rules still apply.

Scope: an account linked to a contractor (account_contractors) reads and writes only its company's work. A work
order belongs to a company through an explicit assignment (order_assignments) of the order or of its weekly parent;
nothing is inferred from older records. Every other route is closed to such accounts whatever their menu rights.
"""
from datetime import date, timedelta
import re

SCHEMA = '''
CREATE TABLE IF NOT EXISTS account_contractors(account TEXT PRIMARY KEY REFERENCES accounts(id),
 contractor TEXT NOT NULL REFERENCES contractors(id), linked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_assignments(work_order TEXT PRIMARY KEY REFERENCES orders(id),
 contractor TEXT NOT NULL REFERENCES contractors(id), note TEXT, assigned_by TEXT, assigned_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_changes(id TEXT PRIMARY KEY, work_order TEXT NOT NULL REFERENCES orders(id),
 contractor TEXT REFERENCES contractors(id), before_day TEXT NOT NULL, after_day TEXT NOT NULL, start_time TEXT,
 reason TEXT NOT NULL, scenario TEXT, parent_change TEXT REFERENCES order_changes(id), confirmed_by TEXT,
 confirmed_at TEXT NOT NULL, acknowledged_by TEXT, acknowledged_at TEXT);
CREATE INDEX IF NOT EXISTS order_changes_by_order ON order_changes(work_order, confirmed_at);
CREATE TABLE IF NOT EXISTS order_reports(id TEXT PRIMARY KEY, work_order TEXT NOT NULL REFERENCES orders(id),
 contractor TEXT NOT NULL REFERENCES contractors(id), report_kind TEXT NOT NULL, report_day TEXT NOT NULL,
 labor_mh REAL, expected_day TEXT, note TEXT, reported_by TEXT, reported_at TEXT NOT NULL, decision TEXT,
 review_note TEXT, reviewed_by TEXT, reviewed_at TEXT, result_id TEXT);
CREATE INDEX IF NOT EXISTS order_reports_by_order ON order_reports(work_order, reported_at);
'''
FIELDS = {
    'order_assignments': ('work_order', 'contractor', 'note'),
    'order_changes': ('id', 'work_order', 'after_day', 'start_time', 'reason', 'scenario'),
    'order_acks': ('id',),
    'order_reports': ('id', 'work_order', 'report_kind', 'report_day', 'labor_mh', 'expected_day', 'note'),
    'order_report_reviews': ('id', 'decision', 'inspection', 'review_note'),
    'account_contractor': ('id', 'contractor'),
}
PREFIXES = {'order_changes': 'OCH', 'order_reports': 'ORP'}
OPTIONAL = {'order_assignments': {'note'}, 'order_changes': {'start_time', 'scenario'},
            'order_reports': {'labor_mh', 'expected_day', 'note'},
            'order_report_reviews': {'inspection', 'review_note'}, 'account_contractor': {'contractor'}}
DATES = {'after_day', 'report_day', 'expected_day'}
NUMBERS = set()
FLOATS = {'labor_mh'}
CHOICES = {'report_kind': ['완료', '지연'], 'decision': ['승인', '반려']}
READS = {'order_assignments', 'order_changes', 'order_reports'}

# Routes an account linked to a contractor may read: its own work (filtered here) and plain reference lists.
SCOPED = {'orders', 'production_results', 'work_logs', 'block_stages', 'contractor_summary', 'hulls', 'blocks',
          'activities', 'contractors', 'my_work', 'order_changes', 'order_reports', 'order_assignments'}
REFERENCE = {'locations', 'equipment', 'centers', 'materials', 'shuttle_network', 'spatial_network', 'shuttle_schedule'}
CONTRACTOR_ROUTES = SCOPED | REFERENCE
EMPTY = {'orders': set(), 'activities': set(), 'blocks': set(), 'hulls': set()}   # a field account not yet linked
CONTRACTOR_ACTIONS = {'order_acks', 'order_reports', 'work_logs'}
TIME = re.compile(r'([01]\d|2[0-3]):[0-5]\d')

# Effective company of each work order: its own assignment, else its weekly parent's.
ASSIGNED = '''SELECT o.id AS work_order, COALESCE(sa.contractor, pa.contractor) AS contractor
 FROM orders o LEFT JOIN order_assignments sa ON sa.work_order=o.id
 LEFT JOIN order_assignments pa ON pa.work_order=o.parent'''


def contractor_of(db, account):
    if not account:
        return None
    row = db.execute('SELECT contractor FROM account_contractors WHERE account=?', (account,)).fetchone()
    return row['contractor'] if row else None


def assigned_to(db, work_order):
    row = db.execute(f'SELECT contractor FROM ({ASSIGNED}) x WHERE work_order=?', (work_order,)).fetchone()
    return row['contractor'] if row else None


def scope(db, contractor):
    """Work orders, activities, blocks and hulls of one company (three queries whatever the row counts)."""
    orders = {row['work_order'] for row in db.execute(f'SELECT work_order FROM ({ASSIGNED}) x WHERE contractor=?',
                                                       (contractor,))}
    activities, blocks, hulls = set(), set(), set()
    for row in db.execute(f'''SELECT a.id, a.block, a.hull FROM orders o JOIN activities a ON a.id=o.activity
            JOIN ({ASSIGNED}) x ON x.work_order=o.id WHERE x.contractor=?''', (contractor,)):
        activities.add(row['id'])
        hulls.add(row['hull'])
        if row['block']:
            blocks.add(row['block'])
    for row in db.execute('''SELECT DISTINCT s.block, b.hull FROM work_logs w JOIN block_stages s ON s.id=w.block_stage
            JOIN blocks b ON b.id=s.block WHERE w.contractor=?''', (contractor,)):
        blocks.add(row['block'])
        hulls.add(row['hull'])
    return {'orders': orders, 'activities': activities, 'blocks': blocks, 'hulls': hulls}


def filter_rows(table, rows, contractor, sets):
    """One route's full rows cut down to one company's (rows come from the shared, cached route read)."""
    keep = {
        'orders': lambda r: r['id'] in sets['orders'],
        'production_results': lambda r: r['work_order'] in sets['orders'],
        'order_changes': lambda r: r['work_order'] in sets['orders'],
        'order_reports': lambda r: r['work_order'] in sets['orders'],
        'order_assignments': lambda r: r['work_order'] in sets['orders'],
        'work_logs': lambda r: r.get('contractor') == contractor,
        'contractor_summary': lambda r: r.get('contractor') == contractor,
        'contractors': lambda r: r['id'] == contractor,
        'block_stages': lambda r: r['block'] in sets['blocks'],
        'blocks': lambda r: r['id'] in sets['blocks'],
        'activities': lambda r: r['id'] in sets['activities'],
        'hulls': lambda r: r['id'] in sets['hulls'],
    }.get(table)
    if keep is None:
        return rows
    return [row for row in rows if keep(row)]


def guard(db, contractor, action, data, api):
    """Writes of a subcontractor account: only its own work, whatever IDs the request names."""
    if action not in CONTRACTOR_ACTIONS:
        raise PermissionError('협력사 계정은 자사 작업의 변경 확인과 실적 회신만 등록할 수 있습니다.')
    if action == 'work_logs' and isinstance(data, dict):
        if data.get('contractor') not in (None, '', contractor):
            raise PermissionError('다른 업체 이름으로 공수를 등록할 수 없습니다.')
        data['contractor'] = contractor
        stage = db.execute('SELECT block FROM block_stages WHERE id=?', (data.get('block_stage'),)).fetchone()
        if stage and stage['block'] not in scope(db, contractor)['blocks']:
            raise PermissionError('배정받은 작업의 블록에만 공수를 등록할 수 있습니다.')


# --- writes ------------------------------------------------------------------------------------

def _monday(day):
    return day - timedelta(days=day.weekday())


def write(db, action, v, api, actor=None):
    require, lookup, now = api.require, api.lookup, api.now()
    today = date.today()
    if action == 'account_contractor':
        account = lookup(db, 'accounts', v['id'])
        if not v['contractor']:
            db.execute('DELETE FROM account_contractors WHERE account=?', (v['id'],))
            return v['id']
        lookup(db, 'contractors', v['contractor'])
        require(account['group_id'] != api.auth.ADMIN_GROUP, '관리자 계정은 협력사에 연결할 수 없습니다.')
        db.execute('''INSERT INTO account_contractors(account, contractor, linked_at) VALUES(?,?,?)
            ON CONFLICT(account) DO UPDATE SET contractor=excluded.contractor, linked_at=excluded.linked_at''',
                   (v['id'], v['contractor'], now))
        return v['id']
    mine = contractor_of(db, actor)
    if action == 'order_assignments':
        order = lookup(db, 'orders', v['work_order'])
        lookup(db, 'contractors', v['contractor'])
        require(order['inspection'] != '합격', '검사 합격으로 끝난 작업지시는 배정을 바꿀 수 없습니다.')
        db.execute('''INSERT INTO order_assignments(work_order, contractor, note, assigned_by, assigned_at)
            VALUES(?,?,?,?,?) ON CONFLICT(work_order) DO UPDATE SET contractor=excluded.contractor,
            note=excluded.note, assigned_by=excluded.assigned_by, assigned_at=excluded.assigned_at''',
                   (v['work_order'], v['contractor'], v['note'], actor, now))
        return v['work_order']
    if action == 'order_changes':
        return change_order(db, v, api, actor, today, now)
    if action == 'order_acks':
        change = lookup(db, 'order_changes', v['id'])
        if not mine or change['contractor'] != mine:
            raise PermissionError('자사에 배정된 작업지시의 변경만 확인할 수 있습니다.')
        require(not change['acknowledged_at'], '이미 확인한 변경입니다.')
        # Acknowledging the latest change also settles earlier ones the company had not opened yet.
        db.execute('''UPDATE order_changes SET acknowledged_by=?, acknowledged_at=? WHERE work_order=?
            AND acknowledged_at IS NULL AND confirmed_at<=?''', (actor, now, change['work_order'], change['confirmed_at']))
        return v['id']
    if action == 'order_reports':
        if not mine:
            raise PermissionError('협력사 계정만 작업 실적을 회신할 수 있습니다.')
        order = lookup(db, 'orders', v['work_order'])
        if assigned_to(db, order['id']) != mine:
            raise PermissionError('자사에 배정된 작업지시에만 회신할 수 있습니다.')
        require(order['inspection'] != '합격', '이미 검사 합격으로 끝난 작업지시입니다.')
        require(not db.execute('''SELECT 1 FROM order_changes WHERE work_order=? AND acknowledged_at IS NULL''',
                               (order['id'],)).fetchone(), '변경된 작업지시를 먼저 확인하세요.')
        require(not db.execute('SELECT 1 FROM order_reports WHERE work_order=? AND decision IS NULL',
                               (order['id'],)).fetchone(), '생산관리자 확인을 기다리는 회신이 있습니다.')
        require(v['report_kind'] in CHOICES['report_kind'], '회신 종류(완료 또는 지연)를 선택하세요.')
        require(api.day(v['report_day']) <= today, '보고일은 오늘 이후일 수 없습니다.')
        if v['report_kind'] == '완료':
            require(v['report_day'] >= order['day'], '완료일은 작업 시작일 이후여야 합니다.')
            require(v['labor_mh'] is not None and 0 < v['labor_mh'] <= 10000, '투입 공수(시간)를 0보다 크게 입력하세요.')
            v['expected_day'] = None
        else:
            require((v['note'] or '').strip(), '지연 사유를 입력하세요.')
            require(v['expected_day'] and api.day(v['expected_day']) >= today, '완료 예상일을 오늘 이후로 입력하세요.')
            require(v['labor_mh'] is None or 0 <= v['labor_mh'] <= 10000, '투입 공수는 0 이상으로 입력하세요.')
        db.execute('''INSERT INTO order_reports(id, work_order, contractor, report_kind, report_day, labor_mh,
            expected_day, note, reported_by, reported_at) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                   (v['id'], order['id'], mine, v['report_kind'], v['report_day'], v['labor_mh'], v['expected_day'],
                    v['note'], actor, now))
        return v['id']
    if action == 'order_report_reviews':
        report = lookup(db, 'order_reports', v['id'])
        require(report['decision'] is None, '이미 확인한 회신입니다.')
        require(v['decision'] in CHOICES['decision'], '승인 또는 반려를 선택하세요.')
        result_id = None
        if v['decision'] == '반려':
            require((v['review_note'] or '').strip(), '반려 사유를 입력하세요.')
        elif report['report_kind'] == '완료':
            require(v['inspection'] in {'합격', '불합격'}, '완료 회신을 승인하려면 검사 결과를 선택하세요.')
            # The existing result entry: same validation (predecessors, children, material issue) and history.
            result_id = api.write(db, 'results', {
                'id': report['work_order'], 'actual': report['report_day'], 'inspection': v['inspection'],
                'result': f"협력사 완료 회신 {report['id']}" + (f" · {report['note']}" if report['note'] else ''),
                'reason': v['review_note'] or '', 'labor_mh': report['labor_mh']}, actor)
        db.execute('''UPDATE order_reports SET decision=?, review_note=?, reviewed_by=?, reviewed_at=?, result_id=?
            WHERE id=?''', (v['decision'], v['review_note'], actor, now, result_id, v['id']))
        return v['id']
    raise ValueError('지원하지 않는 작업입니다.')


def change_order(db, v, api, actor, today, now):
    """Move one work order to another day with a reason. A weekly order takes its open daily orders along."""
    require, lookup = api.require, api.lookup
    order = lookup(db, 'orders', v['work_order'])
    require(order['inspection'] != '합격', '검사 합격으로 끝난 작업지시는 변경할 수 없습니다.')
    require(len((v['reason'] or '').strip()) >= 4, '변경 사유를 4자 이상 입력하세요.')
    require(v['start_time'] is None or TIME.fullmatch(v['start_time']), '시작 시각은 HH:MM으로 입력하세요.')
    require(v['scenario'] is None or len(v['scenario']) <= 600, '근거 시나리오가 너무 깁니다.')
    after = api.day(v['after_day'])
    before = api.day(order['day'])
    require(after != before or v['start_time'], '변경 후 작업일이 지금과 같습니다.')
    require(after >= today, '변경 후 작업일은 오늘 이후여야 합니다.')
    if order['cadence'] == '주간':
        require(after.weekday() == 0, '주간 작업지시는 월요일로 옮기세요.')
    else:
        parent = lookup(db, 'orders', order['parent'])
        require(_monday(api.day(parent['day'])) == _monday(after),
                f"상위 주간 작업지시 {parent['id']}의 주({parent['day']})를 벗어납니다. 주간 작업지시를 먼저 변경하세요.")
    plan = db.execute('SELECT p.start, p.end_exclusive FROM order_plans op JOIN plans p ON p.id=op.plan_id '
                      'WHERE op.work_order=?', (order['id'],)).fetchone()
    if plan:
        require(plan['start'] <= v['after_day'] < plan['end_exclusive'],
                f"발행 계획 기간({plan['start']}~{plan['end_exclusive']}) 밖입니다. 새 계획을 발행한 뒤 변경하세요.")
    delta = after - before

    def record(row, day, parent_change=None):
        # Each order keeps its own company (a daily order may inherit it from its weekly parent).
        number = api.traceability.document_number(db, 'order_changes')
        db.execute('UPDATE orders SET day=? WHERE id=?', (day.isoformat(), row['id']))
        db.execute('''INSERT INTO order_changes(id, work_order, contractor, before_day, after_day, start_time, reason,
            scenario, parent_change, confirmed_by, confirmed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                   (number, row['id'], assigned_to(db, row['id']), row['day'], day.isoformat(), v['start_time'],
                    v['reason'].strip(), v['scenario'], parent_change, actor, now))
        return number

    key = record(order, after)
    if order['cadence'] == '주간' and delta:
        for child in db.execute('''SELECT * FROM orders WHERE parent=? AND (inspection IS NULL OR inspection<>'합격')
                ORDER BY day, id''', (order['id'],)).fetchall():
            record(child, api.day(child['day']) + delta, key)
    return key


# --- reads -------------------------------------------------------------------------------------

def _orders(db, where='', params=()):
    return [dict(row) for row in db.execute(f'''SELECT o.id, o.cadence, o.day, o.instruction, o.parent, o.actual,
        o.inspection, a.id AS activity, a.hull, a.block, a.stage, x.contractor, c.name AS contractor_name,
        b.location AS block_location, cl.location AS work_area
        FROM orders o JOIN activities a ON a.id=o.activity JOIN ({ASSIGNED}) x ON x.work_order=o.id
        LEFT JOIN contractors c ON c.id=x.contractor LEFT JOIN blocks b ON b.id=a.block
        LEFT JOIN operations op ON op.activity=a.id LEFT JOIN center_locations cl ON cl.center=op.center
        {where} ORDER BY o.day, o.id''', params)]


def read(db, table):
    if table == 'order_assignments':
        return [dict(row) for row in db.execute('''SELECT s.*, c.name AS contractor_name, a.hull, a.block, a.stage,
            o.cadence, o.day FROM order_assignments s JOIN orders o ON o.id=s.work_order
            JOIN activities a ON a.id=o.activity LEFT JOIN contractors c ON c.id=s.contractor ORDER BY s.work_order''')]
    if table == 'order_changes':
        return [dict(row) for row in db.execute('''SELECT h.*, c.name AS contractor_name, a.hull, a.block, a.stage,
            o.cadence, o.instruction FROM order_changes h JOIN orders o ON o.id=h.work_order
            JOIN activities a ON a.id=o.activity LEFT JOIN contractors c ON c.id=h.contractor
            ORDER BY h.confirmed_at DESC, h.id DESC''')]
    if table == 'order_reports':
        return [dict(row) for row in db.execute('''SELECT r.*, c.name AS contractor_name, a.hull, a.block, a.stage,
            o.cadence, o.day AS order_day, o.instruction FROM order_reports r JOIN orders o ON o.id=r.work_order
            JOIN activities a ON a.id=o.activity LEFT JOIN contractors c ON c.id=r.contractor
            ORDER BY r.reported_at DESC, r.id DESC''')]
    return None


def my_work(db, contractor, today=None):
    """The company's work orders as field cards: where, when, whether it can start, what needs a reply.
    A fixed number of queries (ten) whatever the number of orders."""
    today = today or date.today()
    company = db.execute('SELECT * FROM contractors WHERE id=?', (contractor,)).fetchone()
    orders = _orders(db, 'WHERE x.contractor=?', (contractor,))
    names = {row['id']: row['name'] for row in db.execute('SELECT id, name FROM locations')}
    changes, reports = {}, {}
    for row in db.execute(f'''SELECT h.* FROM order_changes h JOIN ({ASSIGNED}) x ON x.work_order=h.work_order
            WHERE x.contractor=? ORDER BY h.confirmed_at, h.id''', (contractor,)):
        changes.setdefault(row['work_order'], []).append(dict(row))
    for row in db.execute(f'''SELECT r.* FROM order_reports r JOIN ({ASSIGNED}) x ON x.work_order=r.work_order
            WHERE x.contractor=? ORDER BY r.reported_at, r.id''', (contractor,)):
        reports.setdefault(row['work_order'], []).append(dict(row))
    # Start blockers: materials not yet issued by the work day, predecessor work not passed.
    short = {}
    for row in db.execute(f'''SELECT r.id, r.activity, r.material, r.qty, r.need_day,
            COALESCE((SELECT SUM(i.qty) FROM issues i WHERE i.requirement=r.id), 0) AS issued
            FROM requirements r WHERE r.activity IN (SELECT o.activity FROM orders o JOIN ({ASSIGNED}) x
            ON x.work_order=o.id WHERE x.contractor=?)''', (contractor,)):
        if row['issued'] < row['qty']:
            short.setdefault(row['activity'], []).append(dict(row))
    edges = {}
    for row in db.execute('SELECT activity, predecessor FROM operations WHERE predecessor IS NOT NULL'):
        edges.setdefault(row['activity'], set()).add(row['predecessor'])
    for row in db.execute('SELECT activity, predecessor FROM operation_links'):
        edges.setdefault(row['activity'], set()).add(row['predecessor'])
    passed = {row['id']: row for row in db.execute('SELECT id, stage, actual, inspection FROM activities')}
    lifts = {}
    for row in db.execute('''SELECT block, equipment, work_day, start_hour FROM crane_assignments
            WHERE crane_work='블록 탑재' AND block IS NOT NULL ORDER BY work_day, start_hour'''):
        lifts.setdefault(row['block'], []).append(dict(row))
    by_id = {row['id']: row for row in orders}
    items = []
    for row in orders:
        start = date.fromisoformat(row['day'])
        end = start + timedelta(days=6) if row['cadence'] == '주간' else start
        done = row['inspection'] == '합격'
        history = changes.get(row['id'], [])
        latest = history[-1] if history else None
        replies = reports.get(row['id'], [])
        reply = replies[-1] if replies else None
        pending = bool(reply and reply['decision'] is None)
        needs_ack = bool(latest and not latest['acknowledged_at'])
        blockers = []
        if needs_ack:
            blockers.append('변경된 작업지시 확인 필요')
        for need in short.get(row['activity'], []):
            if not need['need_day'] or need['need_day'] <= end.isoformat():
                blockers.append(f"자재 미출고 {need['material']} {need['issued']:g}/{need['qty']:g} (필요일 {need['need_day'] or '미정'})")
        for prior in sorted(edges.get(row['activity'], ())):
            state = passed.get(prior)
            if not state or not (state['actual'] and state['inspection'] == '합격'):
                blockers.append(f"선행 공정 {prior}{' ' + state['stage'] if state else ''} 미완료")
        if row['parent']:
            parent = by_id.get(row['parent'])
            if parent and parent['inspection'] == '합격':
                blockers.append('상위 주간 작업지시가 이미 종료됨')
        crane = next((lift for lift in lifts.get(row['block'] or '', [])
                      if start.isoformat() <= lift['work_day'] <= end.isoformat()), None)
        if latest and latest['start_time']:
            time, time_basis = latest['start_time'], f"변경 확정 {latest['id']}"
        elif crane:
            time, time_basis = f"{int(crane['start_hour']):02d}:00", f"크레인 {crane['equipment']} 탑재 {crane['work_day']}"
        else:
            time, time_basis = None, '작업지시에 시각 없음 (작업일 기준)'
        location = row['work_area'] or row['block_location']
        item = {
            'order': row['id'], 'cadence': row['cadence'], 'day': row['day'], 'end_day': end.isoformat(),
            'instruction': row['instruction'], 'hull': row['hull'], 'block': row['block'], 'stage': row['stage'],
            'activity': row['activity'], 'parent': row['parent'],
            'location': location, 'location_name': names.get(location) if location else None,
            'location_basis': '작업장(공정 작업 제약)' if row['work_area'] else '블록 마지막 확정 위치' if location else None,
            'start_time': time, 'time_basis': time_basis,
            'status': '완료' if done else '회신 확인 대기' if pending else '진행' if start <= today else '예정',
            'actual': row['actual'], 'inspection': row['inspection'],
            'can_start': not done and not blockers, 'blockers': [] if done else blockers,
            'change': latest, 'changes': len(history), 'needs_ack': needs_ack,
            'report': reply, 'pending_report': pending,
            'needs_report': not done and not pending and start <= today,
            'today': not done and start <= today <= end,
        }
        items.append(item)
    items.sort(key=lambda i: (not i['needs_ack'], not i['today'], not i['needs_report'], i['status'] == '완료',
                              i['day'], i['order']))
    return {
        'contractor': dict(company) if company else {'id': contractor},
        'today': today.isoformat(),
        'counts': {'today': sum(i['today'] for i in items), 'changes': sum(i['needs_ack'] for i in items),
                   'reports': sum(i['needs_report'] for i in items), 'open': sum(i['status'] != '완료' for i in items),
                   'total': len(items)},
        'items': items,
        'rules': {
            'today': '오늘이 작업 기간(일일: 작업일, 주간: 월요일부터 7일) 안에 있고 검사 합격 전인 작업',
            'changes': '생산관리자가 확정한 작업일 변경 중 아직 확인하지 않은 것',
            'reports': '작업 시작일이 오늘 이전이고, 완료·지연 회신이 없거나 반려된 작업',
            'can_start': '변경 확인을 마쳤고, 작업 종료일까지 필요한 자재가 모두 출고됐고, 선행 공정이 검사 합격한 작업',
        },
    }


# --- today's actions for the production manager -----------------------------------------------

LAUNCH_MARGIN_DAYS = 3
ACTION_ROUTES = {'launch': {'erection_plans', 'erection_records', 'hull_milestones'},
                 'inspection': {'erection_plans', 'erection_records'},
                 'overdue': {'erection_plans', 'erection_records'},
                 'replies': {'order_reports'}}
RULES = {
    'launch': f'진수 예정일까지 남은 날이 {LAUNCH_MARGIN_DAYS}일 이하인 호선. 남은 날 = 진수 예정일 − 아직 탑재 검사에 합격하지 '
              '않은 블록의 가장 늦은 탑재 예정일(이미 지났으면 오늘). 진수일에는 도크에 물을 채우므로 0일 이하는 진수 지연 위험입니다.',
    'inspection': '가장 최근 탑재 검사가 불합격이고 그 뒤 합격 기록이 없는 블록, 그리고 최근 작업 검사가 불합격인 작업지시',
    'overdue': '탑재 예정일(변경 예정일이 있으면 그 날)이 오늘보다 앞인데 탑재 검사 합격 기록이 없는 블록',
    'replies': '협력사가 보낸 완료·지연 회신 중 생산관리자가 아직 승인·반려하지 않은 것',
}


def actions(db, routes, today=None):
    """Today's to-do list across every hull, by kind, each item pointing at the hull and block that justify it.
    Categories the account cannot read are left out and named. Five queries whatever the row counts."""
    today = (today or date.today()).isoformat()
    allowed = {kind for kind, need in ACTION_ROUTES.items() if need <= set(routes)}
    out = {kind: [] for kind in allowed}
    if allowed & {'launch', 'inspection', 'overdue'}:
        plans = [dict(row) for row in db.execute('''SELECT p.block, p.baseline, p.forecast, p.destination, b.hull
            FROM erection_plans p JOIN blocks b ON b.id=p.block''')]
        latest = {}
        for row in db.execute('''SELECT id, block, inspection, erect_day, recorded_at FROM erection_records
                ORDER BY block, recorded_at DESC, id DESC'''):
            latest.setdefault(row['block'], dict(row))
        open_plans = [p for p in plans if (latest.get(p['block']) or {}).get('inspection') != '합격']
        if 'overdue' in allowed:
            for p in open_plans:
                due = p['forecast'] or p['baseline']
                if due < today and (latest.get(p['block']) or {}).get('inspection') != '불합격':
                    late = (date.fromisoformat(today) - date.fromisoformat(due)).days
                    out['overdue'].append({'hull': p['hull'], 'block': p['block'], 'day': due, 'days': late,
                                           'text': f"탑재 예정 {due} · {late}일 경과 · 탑재 검사 합격 기록 없음"})
            out['overdue'].sort(key=lambda i: (-i['days'], i['block']))
        if 'inspection' in allowed:
            for p in open_plans:
                record = latest.get(p['block'])
                if record and record['inspection'] == '불합격':
                    out['inspection'].append({'hull': p['hull'], 'block': p['block'], 'day': record['erect_day'],
                                              'document': record['id'],
                                              'text': f"탑재 검사 불합격 {record['id']} ({record['erect_day']}) · 재검사 기록 없음"})
        if 'launch' in allowed:
            launches = {row['hull']: dict(row) for row in db.execute(
                "SELECT hull, forecast, actual FROM hull_milestones WHERE milestone='진수'")}
            last = {}
            for p in open_plans:
                day = max(p['forecast'] or p['baseline'], today)
                if p['hull'] not in last or day > last[p['hull']]['day']:
                    last[p['hull']] = {'day': day, 'block': p['block']}
            for hull, end in sorted(last.items()):
                launch = launches.get(hull)
                if not launch or launch['actual'] or not launch['forecast']:
                    continue
                margin = (date.fromisoformat(launch['forecast']) - date.fromisoformat(end['day'])).days
                if margin <= LAUNCH_MARGIN_DAYS:
                    out['launch'].append({'hull': hull, 'block': end['block'], 'day': launch['forecast'], 'margin': margin,
                                          'text': f"진수 {launch['forecast']} · 마지막 탑재 {end['day']} ({end['block']}) · "
                                                  f"여유 {margin}일" + (' · 진수 지연 위험' if margin <= 0 else '')})
            out['launch'].sort(key=lambda i: (i['margin'], i['hull']))
    if 'inspection' in allowed and 'orders' in routes:
        for row in db.execute('''SELECT o.id, o.actual, a.hull, a.block, a.stage FROM orders o
                JOIN activities a ON a.id=o.activity WHERE o.inspection='불합격' ORDER BY o.actual, o.id'''):
            out['inspection'].append({'hull': row['hull'], 'block': row['block'], 'day': row['actual'], 'document': row['id'],
                                      'text': f"작업 검사 불합격 {row['id']} · {row['stage']} ({row['actual']}) · 재검사 필요"})
    if 'replies' in allowed:
        for row in db.execute('''SELECT r.id, r.work_order, r.report_kind, r.report_day, r.expected_day, r.labor_mh,
                r.note, c.name AS contractor_name, a.hull, a.block FROM order_reports r JOIN orders o ON o.id=r.work_order
                JOIN activities a ON a.id=o.activity LEFT JOIN contractors c ON c.id=r.contractor
                WHERE r.decision IS NULL ORDER BY r.reported_at, r.id'''):
            detail = (f"완료 {row['report_day']} · 공수 {row['labor_mh']:g}h" if row['report_kind'] == '완료'
                      else f"지연 · 완료 예상 {row['expected_day']} · {row['note']}")
            out['replies'].append({'hull': row['hull'], 'block': row['block'], 'day': row['report_day'],
                                   'document': row['id'], 'work_order': row['work_order'],
                                   'text': f"{row['contractor_name'] or ''} {row['work_order']} {detail}".strip()})
    return {'today': today, 'items': out, 'rules': {kind: RULES[kind] for kind in allowed},
            'unavailable': sorted(set(ACTION_ROUTES) - allowed)}
