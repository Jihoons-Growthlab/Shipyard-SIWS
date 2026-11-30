"""ERP 요청 한 건의 구성 비용: PostgreSQL 새 연결, 연결 재사용 쿼리, Redis 명령 왕복. 읽기 전용.

실행(저장소 루트): apps/erp/shipyard-postgres ../../tools/bench/request_breakdown.py
"""
import json
import os
import statistics
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.getcwd())
import cache  # noqa: E402
import storage  # noqa: E402


def timed(fn, n):
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t) * 1000)
    return {"n": n, "p50": round(statistics.median(out), 2), "p95": round(sorted(out)[int(0.95 * n) - 1], 2)}


def main():
    url, redis_url = os.environ["SHIPYARD_DATABASE_URL"], os.environ["SHIPYARD_REDIS_URL"]
    where = lambda u: "local" if urlsplit(u).hostname in ("127.0.0.1", "localhost") else "remote"  # noqa: E731
    out = {"db": where(url), "redis": where(redis_url)}

    def new_connection_query():
        db = storage.Postgres(url)
        storage.begin_read(db)
        db.execute("SELECT 1").fetchone()
        db.close()

    out["pg_new_connection_ms"] = timed(new_connection_query, 30)

    def pooled_query():  # what the ERP server does now: borrow, check, query, return
        db = storage.Postgres(url, pooled=True)
        storage.begin_read(db)
        db.execute("SELECT 1").fetchone()
        db.connection.commit()
        db.close()

    pooled_query()
    out["pg_pooled_query_ms"] = timed(pooled_query, 30)
    db = storage.Postgres(url)
    out["pg_reused_query_ms"] = timed(lambda: db.execute("SELECT 1").fetchone(), 100)
    db.close()
    store = cache.connect(redis_url)
    out["redis_get_ms"] = timed(lambda: store.get("bench:missing"), 100)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
