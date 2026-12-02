"""협력사 작업 화면·오늘 조치할 건 측정: SQL 수와 시간. 읽기 전용(SQLite 사본 대상).

실행(저장소 루트): python3 tools/bench/fieldwork_probe.py <sqlite 사본> <협력사 ID> [--runs 20]
원격 PostgreSQL에는 아직 협력사 배정·변경·회신 표가 없어(ERP 재시작 시 생성) 실제 데이터 사본(SQLite)으로 잰다.
출력은 JSON 한 줄: my_work·scope·actions 각각의 SQL 수와 시간(ms), 배정 작업·조치 항목 수.
"""
import argparse
import json
import sqlite3
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps' / 'erp'))
import fieldwork  # noqa: E402

ROUTES = ['erection_plans', 'erection_records', 'hull_milestones', 'orders', 'order_reports']


def measure(db, run, runs):
    sql = []
    db.set_trace_callback(sql.append)
    result = run(db)
    db.set_trace_callback(None)
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        run(db)
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    return result, {'sql': len(sql), 'p50_ms': round(statistics.median(times), 2),
                    'p95_ms': round(times[min(len(times) - 1, int(0.95 * len(times)))], 2)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('database')
    parser.add_argument('contractor')
    parser.add_argument('--runs', type=int, default=20)
    args = parser.parse_args()
    db = sqlite3.connect(f'file:{args.database}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    work, work_stats = measure(db, lambda d: fieldwork.my_work(d, args.contractor), args.runs)
    _, scope_stats = measure(db, lambda d: fieldwork.scope(d, args.contractor), args.runs)
    board, board_stats = measure(db, lambda d: fieldwork.actions(d, ROUTES), args.runs)
    print(json.dumps({'orders_total': db.execute('SELECT COUNT(*) FROM orders').fetchone()[0],
                      'my_work': {**work_stats, 'items': len(work['items'])}, 'scope': scope_stats,
                      'actions': {**board_stats, 'items': {k: len(v) for k, v in board['items'].items()}}},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
