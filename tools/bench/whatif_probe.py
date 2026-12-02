"""탑재 지연 시뮬레이션 측정: 입력 읽기(SQL 수·시간)와 시나리오 계산 시간. 읽기 전용.

실행(저장소 루트): apps/erp/shipyard-postgres ../../tools/bench/whatif_probe.py [--runs 20]
로컬 비교: SHIPYARD_DB_HOST=127.0.0.1 apps/erp/shipyard-postgres ../../tools/bench/whatif_probe.py
시나리오는 실제 데이터에서 고른다: 남은 블록 중 후행이 가장 많은 블록 5일 지연, 탑재가 가장 많은 크레인 2일 정지,
첫 남은 탑재일부터 이틀 작업 중지. 출력은 JSON 한 줄이며 접속 주소·계정은 담지 않는다(host는 local/remote로만 표시).
"""
import argparse
import json
import os
import statistics
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps' / 'erp'))
import storage  # noqa: E402
import whatif  # noqa: E402


def pct(values, q):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 2)


def stats(values):
    return {'n': len(values), 'p50': pct(values, 0.5), 'p95': pct(values, 0.95), 'mean': round(statistics.mean(values), 2)}


def scenarios(data):
    pending = [row for row in data['baseline'] if row['planning_status'] != whatif.DONE and row['scheduled_day']]
    successors = Counter(p for preds in data['links'].values() for p in preds)

    def reach(block, seen=None):
        seen = set() if seen is None else seen
        for succ, preds in data['links'].items():
            if block in preds and succ not in seen:
                seen.add(succ)
                reach(succ, seen)
        return seen
    candidates = sorted(pending, key=lambda r: (-successors[r['block']], r['scheduled_day']))[:20]
    delayed = max(candidates, key=lambda r: (len(reach(r['block'])), r['block']))
    first = min(r['scheduled_day'] for r in pending)
    crane = Counter(r['crane'] for r in pending if r['crane'] and r['scheduled_day'] >= first).most_common(1)[0][0]
    after = lambda days: (date.fromisoformat(first) + timedelta(days=days)).isoformat()
    return {
        'delay': {'delay': [f'{delayed["block"]}:5']},
        'crane_down': {'crane_down': [f'{crane}:{after(7)}:{after(8)}']},
        'stop': {'stop': [f'{first}:{after(1)}'], 'weekends': ['0']},
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--runs', type=int, default=20)
    a = p.parse_args()
    url = os.environ['SHIPYARD_DATABASE_URL']
    host = urlsplit(url).hostname
    db = storage.Postgres(url)
    storage.begin_read(db)
    out = {'db': 'local' if host in ('127.0.0.1', 'localhost') else 'remote'}
    calls = 0
    execute = db.execute

    def counting(sql, parameters=()):
        nonlocal calls
        calls += 1
        return execute(sql, parameters)
    db.execute = counting
    loads = []
    for _ in range(max(3, a.runs // 4)):
        calls = 0
        t = time.perf_counter()
        data = whatif.load(db)
        loads.append((time.perf_counter() - t) * 1000)
    db.execute = execute
    out['load'] = {'sql_calls': calls, 'blocks': len(data['baseline']), 'crane_jobs': len(data['jobs']), 'ms': stats(loads)}
    out['scenarios'] = {}
    for name, query in scenarios(data).items():
        scenario = whatif.parse(query)
        times, result = [], None
        for _ in range(a.runs):
            t = time.perf_counter()
            result = whatif.run(data, scenario)
            times.append((time.perf_counter() - t) * 1000)
        s = result['summary']
        out['scenarios'][name] = {'query': query, 'ms': stats(times), 'changed_blocks': s['changed_blocks'],
                                  'max_shift_days': s['max_shift_days'], 'launch_risks': s['launch_risks']}
    db.close()
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()
