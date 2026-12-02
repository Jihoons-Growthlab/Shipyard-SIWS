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
