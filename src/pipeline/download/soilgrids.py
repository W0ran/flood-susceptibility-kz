"""SoilGrids 2.0 soil texture, 250 m (ISRIC, CC BY 4.0).

Read straight from ISRIC's public VRT files over HTTP (GDAL /vsicurl/), warped
from the Interrupted Goode Homolosine projection to WGS 84 and cropped to the bbox.

Stored values are SoilGrids "mapped units": clay, sand and silt in g/kg
(divide by 10 for %). Depth-weighted 0-30 cm means are computed later in TG-19.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT

from pipeline.publish import is_valid_raster, write_raster

VRT_URL = "/vsicurl?max_retry=3&retry_delay=1&list_dir=no&url=https://files.isric.org/soilgrids/latest/data/{prop}/{prop}_{depth}_mean.vrt"
PROPERTIES = ("clay", "sand", "silt")
DEPTHS = ("0-5cm", "5-15cm", "15-30cm")
RESOLUTION_DEG = 0.0025  # ~250 m at the equator, ~150-170 m E-W at our latitudes
NODATA = -32768
VERSION = "SoilGrids 2.0 (files.isric.org/soilgrids/latest)"


def layer_name(prop: str, depth: str) -> str:
    return f"soil_{prop}_{depth.replace('-', '_')}"


def read_to_bbox(source: str, bbox, out_path: Path, res: float = RESOLUTION_DEG) -> Path:
    """Warp any raster readable by GDAL to a WGS 84 bbox grid and save it."""
    west, south, east, north = bbox
    width = int(np.ceil((east - west) / res))
    height = int(np.ceil((north - south) / res))
    transform = from_bounds(west, north - height * res, west + width * res, north, width, height)
    with rasterio.open(source) as src:
        src_nodata = src.nodata if src.nodata is not None else NODATA
        with WarpedVRT(
            src,
            crs="EPSG:4326",
            transform=transform,
            width=width,
            height=height,
            resampling=Resampling.bilinear,
            src_nodata=src_nodata,
            nodata=NODATA,
        ) as vrt:
            data = vrt.read(1)
    profile = {
        "driver": "GTiff",
        "crs": "EPSG:4326",
        "transform": transform,
        "width": width,
        "height": height,
        "count": 1,
        "dtype": "int16",
        "nodata": NODATA,
        "compress": "deflate",
    }
    values = np.where(data == NODATA, NODATA, np.round(data)).astype("int16")
    return write_raster(out_path, values, profile)


def fetch(
    bbox, out_dir: Path, tiles_dir: Path, *, force: bool = False, source_template: str = VRT_URL
) -> list[Path]:
    paths = []
    for prop in PROPERTIES:
        for depth in DEPTHS:
            out = out_dir / f"{layer_name(prop, depth)}.tif"
            if force or not is_valid_raster(out):
                read_to_bbox(source_template.format(prop=prop, depth=depth), bbox, out)
            paths.append(out)
    return paths
