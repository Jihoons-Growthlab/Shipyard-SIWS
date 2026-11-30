"""DB 측정: 왕복 지연, 탑재 일정 계산의 SQL 횟수·시간, 데이터 규모. 읽기 전용.

실행(저장소 루트): apps/erp/shipyard-postgres ../../tools/bench/db_probe.py [--rounds 200]
로컬 비교: SHIPYARD_DB_HOST=127.0.0.1 apps/erp/shipyard-postgres ../../tools/bench/db_probe.py
출력은 JSON 한 줄이며 접속 주소·계정은 담지 않는다(host는 local/remote로만 표시).
"""
import argparse
import json
import os
import statistics
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.getcwd())  # shipyard-postgres runs from apps/erp
import resources  # noqa: E402
import storage  # noqa: E402


def pct(values, q):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 2)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rounds", type=int, default=200)
    p.add_argument("--schedule-runs", type=int, default=3)
    a = p.parse_args()
    url = os.environ["SHIPYARD_DATABASE_URL"]
    host = urlsplit(url).hostname
    db = storage.Postgres(url)
    out = {"db": "local" if host in ("127.0.0.1", "localhost") else "remote"}

    db.execute("SELECT 1").fetchone()
    rtt = []
    for _ in range(a.rounds):
        t = time.perf_counter()
        db.execute("SELECT 1").fetchone()
        rtt.append((time.perf_counter() - t) * 1000)
    out["select1_ms"] = {"n": a.rounds, "p50": pct(rtt, 0.5), "p95": pct(rtt, 0.95), "mean": round(statistics.mean(rtt), 2)}

    # Count every statement erection_schedule() sends, the N+1 evidence.
    calls = 0
    execute = db.execute

    def counting(sql, parameters=()):
        nonlocal calls
        calls += 1
        return execute(sql, parameters)

    db.execute = counting
    times = []
    for _ in range(a.schedule_runs):
        calls = 0
        t = time.perf_counter()
        rows = resources.erection_schedule(db)
        times.append(time.perf_counter() - t)
    db.execute = execute
    out["erection_schedule"] = {"rows": len(rows), "sql_calls": calls, "runs": a.schedule_runs,
                                "seconds_p50": round(statistics.median(times), 2)}

    one = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
    out["scale"] = {
        "tables": one("SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"),
        "db_size_mb": round(one("SELECT pg_database_size(current_database())") / 1e6, 1),
        "rows_total_est": int(one("SELECT coalesce(sum(n_live_tup),0) FROM pg_stat_user_tables")),
        **{t: one(f"SELECT count(*) FROM {t}") for t in
           ("hulls", "blocks", "erection_plans", "orders", "moves", "requirements", "equipment", "road_links")},
    }
    db.close()
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
