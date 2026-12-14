import importlib.metadata
import json
import os
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import morecantile
import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from src.api.tiles.benchmark import measure
from src.storage.database import connect

pytestmark = pytest.mark.postgis
tms = morecantile.tms.get("WebMercatorQuad")


def requests_for_scene(root: Path, scene: str, layer: str, size: int, limit: int) -> list[str]:
    with rasterio.open(root / scene / "valid.tif") as source:
        valid = source.read(1)
        transformer = Transformer.from_crs(source.crs, 4326, always_xy=True)
        points = [
            transformer.transform(*(source.transform @ (int(c) + 0.5, int(r) + 0.5)))
            for r in np.linspace(1, source.height - 2, 64, dtype=int)
            for c in np.linspace(1, source.width - 2, 64, dtype=int)
            if valid[r, c] == 1
        ]
    pools = {
        z: list(dict.fromkeys(tms.tile(lon, lat, z) for lon, lat in points))
        for z in (8, 10, 12, 14, 16)
    }
    selected = []
    for index in range(max(map(len, pools.values()))):
        for zoom in pools:
            if index < len(pools[zoom]):
                tile = pools[zoom][index]
                selected.append(
                    f"/tiles/petropavl/{tile.z}/{tile.x}/{tile.y}.png?run_id={scene}"
                    f"&layer={layer}&tile_size={size}&data_kind=synthetic_test"
                )
                if len(selected) == limit:
                    return selected
    raise AssertionError("Insufficient distinct intersecting tiles")


def test_http_tile_benchmark(tile_data: dict, tile_process: Any) -> None:
    output = os.environ.get("TG26_BENCHMARK_OUTPUT")
    cases = [
        (scene, layer, 256)
        for scene in ("synthetic-large-utm42", "synthetic-rotated-utm39")
        for layer in ("classes", "rf_score")
    ]
    if output:
        cases.append(("synthetic-large-utm42", "rf_score", 512))
    else:
        cases = cases[:1]
    report: dict[str, Any] = {
        "notice": "SYNTHETIC SOFTWARE BENCHMARK; no real predictions or production performance",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "logical_cpus": os.cpu_count(),
        "packages": {
            package: importlib.metadata.version(package)
            for package in (
                "fastapi",
                "titiler.core",
                "rio-tiler",
                "rasterio",
                "morecantile",
                "pyproj",
                "Pillow",
                "numpy",
            )
        },
        "cold_definition": "New server; empty application/GDAL caches; OS cache retained",
        "warm_definition": "All measured URLs fetched once before timing in same process",
        "transport": "Separate one-worker Uvicorn; loopback HTTP/1.1; full body; keep-alive",
        "percentile": "nearest rank",
        "acceptance": "maximum <=1000ms and error_rate=0; p95 is descriptive",
        "settings": {
            key: getattr(tile_data["settings"], key)
            for key in (
                "xyz_cache_bytes",
                "xyz_cache_entries",
                "xyz_render_workers",
                "xyz_tile_sizes",
            )
        },
        "scenes": [],
        "results": [],
        "completed": False,
    }
    for scene in ("synthetic-large-utm42", "synthetic-rotated-utm39"):
        run = tile_data["runs"][scene]
        paths = list((tile_data["root"] / scene).glob("*.tif"))
        with rasterio.open(tile_data["root"] / scene / "rf_score.tif") as source:
            report["scenes"].append(
                {
                    "run_id": scene,
                    "data_kind": "synthetic_test",
                    "shape": list(source.shape),
                    "crs": source.crs.to_string(),
                    "transform": list(source.transform)[:6],
                    "overviews": source.overviews(1),
                    "files": {path.name: path.stat().st_size for path in paths},
                    "grid_sha256": run["grid_sha256"],
                    "classification_id": run["classification_id"],
                }
            )
    for scene, layer, size in cases:
        urls = requests_for_scene(tile_data["root"], scene, layer, size, 200 if output else 4)
        for temperature in ("cold", "warm"):
            with (
                tile_process(tile_data["settings"]) as base_url,
                httpx.Client(
                    base_url=base_url,
                    timeout=30,
                    limits=httpx.Limits(max_connections=20, max_keepalive_connections=20),
                ) as client,
            ):
                priming = None
                if temperature == "warm":
                    priming = measure(client, urls, 20 if output else 4)
                    assert priming["error_rate"] == 0
                result = measure(client, urls, 20 if output else 4)
                result.update(
                    scene=scene,
                    layer=layer,
                    tile_size=size,
                    scenario=temperature,
                    warmup_requests=len(urls) if priming else 0,
                    unique_urls=len(set(urls)),
                )
                report["results"].append(result)
                if output:
                    Path(output).write_text(json.dumps(report, indent=2), encoding="utf-8")
                assert result["error_rate"] == 0
                if temperature == "warm":
                    assert result["cache_hit_rate"] == 1
                if (
                    output
                    and scene == cases[0][0]
                    and layer == cases[0][1]
                    and temperature == "warm"
                ):
                    data = client.get(
                        "/api/v1/tiles/petropavl/tilejson.json?run_id="
                        + scene
                        + "&data_kind=synthetic_test"
                    ).json()
                    Path(output).with_name("tilejson-example-synthetic.json").write_text(
                        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                    Path(output).with_name("tile-preview-synthetic.png").write_bytes(
                        client.get(urls[-1]).content
                    )
    if output:
        with connect(tile_data["owner_dsn"]) as conn:
            report["database"] = conn.execute(
                "SELECT version() AS postgres,PostGIS_Full_Version() AS postgis"
            ).fetchone()
        report["measured_at_utc"] = datetime.now(UTC).isoformat()
        report["completed"] = True
        report["passes_1s_maximum"] = all(r["passes_1s_maximum"] for r in report["results"])
        Path(output).write_text(json.dumps(report, indent=2), encoding="utf-8")
        assert report["passes_1s_maximum"], "TG26 maximum tile latency exceeds one second"
