import math
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx


def summarize(samples: list[dict[str, Any]]) -> dict[str, Any]:
    elapsed = sorted(sample["latency_ms"] for sample in samples)
    errors = sum(sample["status"] != 200 or not sample["png"] for sample in samples)
    hits = sum(sample["cache"] == "HIT" for sample in samples)
    coalesced = sum(sample["cache"] == "COALESCED" for sample in samples)
    exceeded = sum(sample["latency_ms"] > 1000 for sample in samples)
    return {
        "requests": len(samples),
        "median_ms": statistics.median(elapsed),
        "p95_ms": elapsed[math.ceil(0.95 * len(samples)) - 1],
        "maximum_ms": max(elapsed),
        "over_1s_count": exceeded,
        "over_1s_fraction": exceeded / len(samples),
        "error_rate": errors / len(samples),
        "cache_hit_rate": hits / len(samples),
        "coalesced_rate": coalesced / len(samples),
        "cache_statuses": dict(Counter(sample["cache"] for sample in samples)),
        "passes_1s_maximum": exceeded == 0 and errors == 0,
    }


def measure(client: httpx.Client, paths: list[str], concurrency: int) -> dict[str, Any]:
    if not paths or not 1 <= concurrency <= 20:
        raise ValueError("Require requests and concurrency between 1 and 20")

    def request(index: int) -> dict[str, Any]:
        path = paths[index]
        start = time.perf_counter()
        try:
            response = client.get(path)
            content = response.read()
            elapsed = (time.perf_counter() - start) * 1000
            return {
                "index": index,
                "path": path,
                "zoom": int(path.split("/")[3]),
                "latency_ms": elapsed,
                "status": response.status_code,
                "png": content.startswith(b"\x89PNG\r\n\x1a\n"),
                "cache": response.headers.get("x-tile-cache", "NONE"),
                "bytes": len(content),
            }
        except httpx.HTTPError:
            return {
                "index": index,
                "path": path,
                "zoom": int(path.split("/")[3]),
                "latency_ms": (time.perf_counter() - start) * 1000,
                "status": 0,
                "png": False,
                "cache": "NONE",
                "bytes": 0,
            }

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        samples = list(pool.map(request, range(len(paths))))
    return {
        **summarize(samples),
        "concurrency": concurrency,
        "elapsed_s": time.perf_counter() - start,
        "per_zoom": {
            str(z): summarize([s for s in samples if s["zoom"] == z])
            for z in sorted({s["zoom"] for s in samples})
        },
        "samples": samples,
    }
