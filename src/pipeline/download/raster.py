"""Helpers shared by raster downloaders."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path

import rasterio
from rasterio.merge import merge


def mosaic_to_bbox(tiles: list, bbox, out_path: Path, nodata=None) -> Path:
    """Merge tiles (paths or GDAL URLs) and crop them to a WGS 84 bbox.

    Only the windows inside the bbox are read, so remote COG tiles stay cheap.
    """
    if not tiles:
        raise ValueError("no tiles to merge")
    with ExitStack() as stack:
        sources = [stack.enter_context(rasterio.open(p)) for p in tiles]
        profile = sources[0].profile.copy()
        nodata = profile.get("nodata") if nodata is None else nodata
        data, transform = merge(sources, bounds=tuple(bbox), nodata=nodata)
    profile.update(
        driver="GTiff",
        height=data.shape[1],
        width=data.shape[2],
        count=data.shape[0],
        transform=transform,
        nodata=nodata,
        compress="deflate",
        tiled=True,
        blockxsize=256,
        blockysize=256,
    )
    profile.pop("photometric", None)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out_path, "w", **profile) as dst:
        dst.write(data)
    return out_path
