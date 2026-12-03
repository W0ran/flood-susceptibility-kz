"""Copernicus DEM GLO-30 adapter.

The downloader itself is written in TG-18 by Zhandos (src/pipeline/download_dem.py,
PR #14). This adapter calls it with the city's processing extent and stores the
result as data/raw/<city>/dem.tif, so the CLI and the other steps see one layout.
"""

from __future__ import annotations

import importlib
from pathlib import Path


def fetch(bbox, out_dir: Path, tiles_dir: Path, *, force: bool = False) -> Path:
    out = out_dir / "dem.tif"
    if out.exists() and not force:
        return out
    try:
        module = importlib.import_module("pipeline.download_dem")
    except ModuleNotFoundError as exc:
        raise RuntimeError("The DEM downloader comes with PR #14 (TG-18); merge it first.") from exc
    work_dir = tiles_dir / "dem"
    result = Path(module.download_dem("city", bbox, work_dir))
    out.parent.mkdir(parents=True, exist_ok=True)
    result.replace(out)
    return out
