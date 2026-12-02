"""Read-only GET /api/hull_progress_dashboard implementation and access policy."""
from datetime import datetime, timedelta, timezone

ROUTE = 'hull_progress_dashboard'
REQUIRED_ROUTES = frozenset({'hull_progress', 'erection_plans', 'erection_records'})
KST = timezone(timedelta(hours=9))

# Aggregate each source separately to avoid multiplying hours when a stage has
# multiple logs or a block has multiple inspections.
SUMMARY = """
WITH planned AS (
    SELECT b.hull, SUM(s.planned_mh) AS hours
    FROM block_stages s JOIN blocks b ON b.id = s.block
    GROUP BY b.hull
), actual AS (
    SELECT b.hull, SUM(w.manhours) AS hours
    FROM work_logs w JOIN block_stages s ON s.id = w.block_stage
    JOIN blocks b ON b.id = s.block
    WHERE w.work_day <= ?
    GROUP BY b.hull
), inspections AS (
    SELECT block, inspection,
           ROW_NUMBER() OVER (PARTITION BY block ORDER BY recorded_at DESC, id DESC) AS rank
    FROM erection_records
    WHERE erect_day <= ?
), erection AS (
    SELECT b.hull, COUNT(*) AS planned_blocks,
           SUM(CASE WHEN i.inspection = '합격' THEN 1 ELSE 0 END) AS completed_blocks,
           SUM(CASE WHEN p.forecast < ? AND (i.inspection IS NULL OR i.inspection <> '합격')
                    THEN 1 ELSE 0 END) AS delayed_blocks
    FROM erection_plans p JOIN blocks b ON b.id = p.block
    LEFT JOIN inspections i ON i.block = p.block AND i.rank = 1
    GROUP BY b.hull
)
SELECT h.id AS hull, h.name, COALESCE(p.hours, 0) AS planned_mh,
       COALESCE(a.hours, 0) AS actual_mh,
       COALESCE(e.planned_blocks, 0) AS planned_blocks,
       COALESCE(e.completed_blocks, 0) AS completed_blocks,
       COALESCE(e.delayed_blocks, 0) AS delayed_blocks
FROM hulls h
LEFT JOIN planned p ON p.hull = h.id
LEFT JOIN actual a ON a.hull = h.id
LEFT JOIN erection e ON e.hull = h.id
ORDER BY h.id
"""


def read(db, granted_routes, *, as_of=None):
    """Return current plans and actuals through the supplied date (KST today by default)."""
    if not REQUIRED_ROUTES.issubset(granted_routes):
        raise PermissionError('공수 진척, 탑재 계획과 검사 실적을 모두 조회할 권한이 필요합니다.')
    day = (as_of or datetime.now(KST).date()).isoformat()
    rows = []
    for row in db.execute(SUMMARY, (day, day, day)):
        item = dict(row)
        plan = item['planned_blocks']
        item['erection_progress_pct'] = round(100 * item['completed_blocks'] / plan, 1) if plan else None
        rows.append(item)
    return {'as_of': day, 'hulls': rows}


# One hull, block by block, for the 3D view: plan, latest inspection, optional geometry/details (own read rights).
BLOCKS = """
WITH inspections AS (
    SELECT block, erect_day, inspection,
           ROW_NUMBER() OVER (PARTITION BY block ORDER BY recorded_at DESC, id DESC) AS rank
    FROM erection_records
    WHERE erect_day <= ?
)
SELECT b.id AS block, p.baseline, p.forecast, i.erect_day, i.inspection,
       g.x_min, g.x_max, g.y_min, g.y_max, g.z_min, g.z_max, g.cog_x, g.cog_y, g.cog_z,
       d.zone, d.assembly, d.weight_t
FROM blocks b
LEFT JOIN erection_plans p ON p.block = b.id
LEFT JOIN inspections i ON i.block = b.id AND i.rank = 1
LEFT JOIN block_geometry g ON g.block = b.id
LEFT JOIN block_details d ON d.block = b.id
WHERE b.hull = ?
ORDER BY COALESCE(i.erect_day, p.forecast, '9999'), b.id
"""
STAGES = """
WITH logged AS (
    SELECT block_stage, SUM(manhours) AS hours, MAX(progress_pct) AS progress
    FROM work_logs WHERE work_day <= ? GROUP BY block_stage
)
SELECT s.block, s.assembly_stage AS stage, s.planned_mh, s.forecast, s.actual,
       COALESCE(l.hours, 0) AS actual_mh, COALESCE(l.progress, 0) AS progress_pct
FROM block_stages s JOIN blocks b ON b.id = s.block
LEFT JOIN logged l ON l.block_stage = s.id
WHERE b.hull = ?
ORDER BY s.block, s.baseline, s.id
"""
BOX = ('x_min', 'x_max', 'y_min', 'y_max', 'z_min', 'z_max')


def status(block, day):
    """done (latest inspection passed) · late (forecast before the day) · building (hours logged) · planned · unplanned."""
    if block['inspection'] == '합격':
        return 'done'
    if not block['forecast']:
        return 'unplanned'
    if block['forecast'] < day:
        return 'late'
    return 'building' if block['actual_mh'] else 'planned'


def read_hull(db, granted_routes, hull, *, as_of=None):
    """Blocks of one hull with stage hours; two SQL statements whatever the block count."""
    if not REQUIRED_ROUTES.issubset(granted_routes):
        raise PermissionError('공수 진척, 탑재 계획과 검사 실적을 모두 조회할 권한이 필요합니다.')
    if not hull or len(hull) > 40:
        raise ValueError('호선을 지정하세요.')
    day = (as_of or datetime.now(KST).date()).isoformat()
    name = db.execute('SELECT name FROM hulls WHERE id = ?', (hull,)).fetchone()
    if not name:
        raise ValueError('등록되지 않은 호선입니다.')
    geometry = 'block_geometry' in granted_routes
    details = 'block_details' in granted_routes
    stages = {}
    for row in db.execute(STAGES, (day, hull)):
        row = dict(row)
        stages.setdefault(row.pop('block'), []).append(row)
    blocks = []
    for row in db.execute(BLOCKS, (day, hull)):
        row = dict(row)
        item = {'block': row['block'], 'baseline': row['baseline'], 'forecast': row['forecast'],
                'erect_day': row['erect_day'], 'inspection': row['inspection'],
                'stages': stages.get(row['block'], [])}
        item['planned_mh'] = sum(stage['planned_mh'] for stage in item['stages'])
        item['actual_mh'] = sum(stage['actual_mh'] for stage in item['stages'])
        item['status'] = status(item, day)
        if geometry and row['x_min'] is not None:
            item['box'] = [row[key] for key in BOX]
            item['cog'] = [row['cog_x'], row['cog_y'], row['cog_z']]
        if details and row['zone'] is not None:
            item.update(zone=row['zone'], assembly=row['assembly'], weight_t=row['weight_t'])
        blocks.append(item)
    return {'as_of': day, 'hull': hull, 'name': name[0] if not hasattr(name, 'keys') else name['name'],
            'geometry': geometry, 'blocks': blocks}
