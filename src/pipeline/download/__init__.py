"""`download` step: fetch open data for a city's processing area into data/raw/<city>/.

    python -m pipeline download --city petropavl                 # every source
    python -m pipeline download --city all --source worldcover   # one source

Downloads are skipped when a valid file already exists (use --force to redo).
Each source that is actually fetched is recorded with its UTC time in
data/raw/<city>/provenance.json (see pipeline.provenance).
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path

from pipeline import provenance
from pipeline.aoi import aoi_bounds
from pipeline.config import Settings
from pipeline.paths import RAW_DIR, raw_dir

# source -> module with fetch(bbox, out_dir, tiles_dir, force=...)
SOURCES: dict[str, str] = {
    "dem": "pipeline.download.dem",
    "worldcover": "pipeline.download.worldcover",
    "osm": "pipeline.download.osm",
    "soilgrids": "pipeline.download.soilgrids",
    "climate": "pipeline.download.climate",
}


def fetcher(source: str) -> Callable:
    if source not in SOURCES:
        raise SystemExit(f"Unknown source: {source}. Available: {', '.join(SOURCES)}")
    return importlib.import_module(SOURCES[source]).fetch


def run(
    settings: Settings, city_id: str, sources=None, force: bool = False, root: Path = RAW_DIR, **_
) -> dict[str, object]:
    bbox = aoi_bounds(settings, city_id, "processing")
    out_dir = raw_dir(city_id, root)
    tiles_dir = root / "_tiles"  # shared by cities, so tiles are downloaded once
    results: dict[str, object] = {}
    failed: dict[str, str] = {}
    for source in sources or list(SOURCES):
        print(f"[{city_id}] {source} ...", flush=True)
        before = provenance.snapshot(out_dir)
        try:
            results[source] = fetcher(source)(bbox, out_dir, tiles_dir, force=force)
        except SystemExit:
            raise
        except Exception as exc:  # report and continue with the other sources
            failed[source] = f"{type(exc).__name__}: {exc}"
            print(f"[{city_id}] {source} FAILED: {failed[source]}", flush=True)
        else:
            module = importlib.import_module(SOURCES[source])
            written = provenance.changed(before, provenance.snapshot(out_dir))
            provenance.record(out_dir, source, written, getattr(module, "VERSION", None))
            print(f"[{city_id}] {source} done", flush=True)
    if failed:
        raise SystemExit(f"[{city_id}] failed sources: {', '.join(failed)}")
    return results
