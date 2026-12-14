"""Real HTTP timing (full response body), never production-performance evidence."""

import math
import os
import platform
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx


def benchmark(base_url, cases, *, requests=200, concurrency=4, warmup=20):
    if requests < 1 or not 1 <= concurrency <= 32 or not 0 <= warmup <= 1000:
        raise ValueError("Invalid benchmark limits")
    results = []
    with httpx.Client(base_url=base_url, timeout=15) as client:
        for name, path, expected in cases:
            for _ in range(warmup):
                response = client.get(path)
                response.read()
                if response.status_code != expected:
                    raise RuntimeError("Benchmark warm-up contract failed: " + name)

            def request(_, request_path=path):
                started = time.perf_counter()
                try:
                    response = client.get(request_path)
                    response.read()
                    status = response.status_code
                except httpx.HTTPError:
                    status = 0
                return (time.perf_counter() - started) * 1000, status

            wall = time.perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as executor:
                samples = list(executor.map(request, range(requests)))
            elapsed = time.perf_counter() - wall
            times = sorted(t for t, _ in samples)
            errors = sum(s != expected for _, s in samples)
            results.append(
                {
                    "endpoint": name,
                    "requests": requests,
                    "concurrency": concurrency,
                    "warmup": warmup,
                    "expected_status": expected,
                    "median_ms": statistics.median(times),
                    "p95_ms": times[math.ceil(0.95 * requests) - 1],
                    "maximum_ms": max(times),
                    "error_rate": errors / requests,
                    "elapsed_s": elapsed,
                    "http_error_response_rate": sum(s >= 400 or s == 0 for _, s in samples)
                    / requests,
                    "passes_500ms": times[math.ceil(0.95 * requests) - 1] <= 500 and errors == 0,
                }
            )
    return {
        "measured_at_utc": datetime.now(UTC).isoformat(),
        "notice": "SYNTHETIC SOFTWARE HTTP BENCHMARK; not production performance",
        "transport": "loopback TCP HTTP/1.1, full response read, keep-alive, warm cache",
        "python": platform.python_version(),
        "logical_cpus": os.cpu_count(),
        "platform": platform.platform(),
        "percentile": "nearest-rank",
        "results": results,
    }
