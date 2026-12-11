"""Reproducible synthetic point query benchmark; all fixture rows roll back."""

import random
import statistics
import time
import uuid

from src.storage.queries import POINT_SQL


def benchmark(connection, *, districts=10000, queries=1000, seed=24):
    if not 1 <= districts <= 1000000 or not 20 <= queries <= 100000:
        raise ValueError("Use 1..1000000 districts and 20..100000 queries")
    version = f"synthetic-benchmark-{uuid.uuid4()}"
    rng = random.Random(seed)
    side = 1000
    with connection.transaction(force_rollback=True):
        connection.execute(
            """INSERT INTO flood.boundaries
            (city_id,data_kind,boundary_kind,admin_code,name,version,source_uri,source_sha256,
             license,geometry_sha256,geom)
            SELECT 'petropavl','synthetic_test','district','bench-'||n,'SYNTHETIC TEST',%s,
            'urn:synthetic:tg24-benchmark',repeat('0',64),'synthetic fixture',repeat('0',64),
            ST_Multi(ST_MakeEnvelope(50+(n %% 1000)*0.001,47+(n/1000)*0.001,
              50+(n %% 1000)*0.001+0.001,47+(n/1000)*0.001+0.001,4326))
            FROM generate_series(0,%s) n""",
            (version, districts - 1),
        )
        connection.execute("ANALYZE flood.boundaries")
        parameters = []
        for _ in range(queries + 50):
            n = rng.randrange(districts)
            parameters.append(
                (
                    50 + (n % side) * 0.001 + 0.0005,
                    47 + (n // side) * 0.001 + 0.0005,
                    "synthetic_test",
                    version,
                )
            )
        durations = []
        for i, args in enumerate(parameters):
            started = time.perf_counter_ns()
            rows = connection.execute(POINT_SQL, args).fetchall()
            elapsed = (time.perf_counter_ns() - started) / 1e6
            if len(rows) != 1:
                raise ValueError("Synthetic benchmark fixture/query mismatch")
            if i >= 50:
                durations.append(elapsed)
        plan = connection.execute(
            "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + POINT_SQL, parameters[-1]
        ).fetchone()["QUERY PLAN"]
        versions = connection.execute(
            "SELECT version() AS postgres,PostGIS_Full_Version() AS postgis"
        ).fetchone()
        ordered = sorted(durations)
        return {
            "notice": "SYNTHETIC SOFTWARE BENCHMARK; no production performance claim",
            "districts": districts,
            "queries": queries,
            "warmup_queries": 50,
            "seed": seed,
            "median_ms": statistics.median(durations),
            "p95_ms": ordered[__import__("math").ceil(0.95 * queries) - 1],
            "maximum_ms": max(durations),
            "criterion_ms": 100,
            "all_below_100ms": max(durations) < 100,
            "measurement": "client execute+fetchall over PostgreSQL connection; warm cache",
            "explain_analyze": plan,
            "versions": versions,
        }
