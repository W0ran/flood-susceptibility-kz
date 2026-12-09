"""`align` step: put every raw raster of a city on the common grid.

The grid covers the city's processing area in its UTM zone with 30 m cells
(see pipeline.grid). Resampling depends on what a layer holds:

* categorical layers (land cover)   -> mode: the most common class among the 10 m
                                       cells inside each 30 m cell
* continuous layers (elevation,     -> bilinear
  soil, climate)

Output: data/interim/<city>/<layer>.tif, all with identical CRS, transform and size.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

from pipeline.aoi import aoi_bounds
from pipeline.config import Settings
from pipeline.grid import Grid, grid_for_bbox, utm_epsg
from pipeline.paths import INTERIM_DIR, RAW_DIR, interim_dir, raw_dir
from pipeline.publish import write_raster

CATEGORICAL = {"worldcover"}


def resampling_for(layer: str) -> Resampling:
    return Resampling.mode if layer in CATEGORICAL else Resampling.bilinear


def city_grid(settings: Settings, city_id: str) -> Grid:
    city = settings.city(city_id)
    bbox = aoi_bounds(settings, city.id, "processing")
    return grid_for_bbox(bbox, settings.resolution_m, utm_epsg(*city.center))


def output_format(layer: str, nodata: float = -9999.0) -> tuple[str, float]:
    """dtype and NoData of an aligned layer."""
    return ("uint8", 0) if layer in CATEGORICAL else ("float32", nodata)


def matches_grid(path: Path, grid: Grid, dtype: str, nodata: float) -> bool:
    """True if an aligned file is readable and sits exactly on `grid`."""
    try:
        with rasterio.open(path) as src:
            return (
                src.crs == grid.crs
                and src.transform.almost_equals(grid.transform)
                and (src.width, src.height) == (grid.width, grid.height)
                and src.count == 1
                and src.dtypes[0] == dtype
                and src.nodata == nodata
            )
    except Exception:
        return False


def align_raster(src_path: Path, grid: Grid, out_path: Path, nodata: float = -9999.0) -> Path:
    layer = src_path.stem
    dtype, dst_nodata = output_format(layer, nodata)
    with rasterio.open(src_path) as src:
        destination = np.full((grid.height, grid.width), dst_nodata, dtype=dtype)
        reproject(
            source=rasterio.band(src, 1),
            destination=destination,
            src_nodata=src.nodata,
            dst_transform=grid.transform,
            dst_crs=grid.crs,
            dst_nodata=dst_nodata,
            resampling=resampling_for(layer),
        )
    return write_raster(out_path, destination, grid.profile(dtype=dtype, nodata=dst_nodata))


def run(
    settings: Settings,
    city_id: str,
    force: bool = False,
    raw_root: Path = RAW_DIR,
    interim_root: Path = INTERIM_DIR,
    **_,
) -> list[Path]:
    grid = city_grid(settings, city_id)
    sources = sorted(raw_dir(city_id, raw_root).glob("*.tif"))
    if not sources:
        raise SystemExit(f"[{city_id}] nothing to align: run the download step first")
    out = []
    for src in sources:
        target = interim_dir(city_id, interim_root) / src.name
        dtype, nodata = output_format(src.stem, settings.nodata)
        if target.exists() and not force:
            if matches_grid(target, grid, dtype, nodata):
                out.append(target)
                continue
            print(f"[{city_id}] {src.name}: cached file is not on the current grid, re-aligning")
        out.append(align_raster(src, grid, target, settings.nodata))
        print(f"[{city_id}] aligned {src.name} ({resampling_for(src.stem).name})")
    print(f"[{city_id}] grid EPSG:{grid.crs.to_epsg()}, {grid.width} x {grid.height} cells")
    return out
