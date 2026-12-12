"""Copernicus DEM GLO-30 adapter.

The downloader itself is written in TG-18 by Zhandos (src/pipeline/download_dem.py,
PR #14). This adapter calls it with the city's processing extent and stores the
result as data/raw/<city>/dem.tif, so the CLI and the other steps see one layout.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

from pipeline.publish import is_valid_raster, temp_path

VERSION = "Copernicus DEM GLO-30 Public (2021 release), AWS bucket copernicus-dem-30m"


def fetch(bbox, out_dir: Path, tiles_dir: Path, *, force: bool = False) -> Path:
    out = out_dir / "dem.tif"
    if is_valid_raster(out) and not force:
        return out
    try:
        module = importlib.import_module("pipeline.download_dem")
    except ModuleNotFoundError as exc:
        raise RuntimeError("The DEM downloader comes with PR #14 (TG-18); merge it first.") from exc
    work_dir = tiles_dir / "dem"
    result = Path(module.download_dem("city", bbox, work_dir))
    out.parent.mkdir(parents=True, exist_ok=True)
    if not is_valid_raster(result):
        raise RuntimeError(f"DEM mosaic {result} is not a readable raster")
    tmp = temp_path(out)
    result.replace(tmp)  # same disk as out, then an atomic swap
    os.replace(tmp, out)
    return out
