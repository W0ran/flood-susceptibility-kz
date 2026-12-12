"""ESA WorldCover 10 m 2021 v200 land cover (CC BY 4.0).

Tiles are 3 x 3 degree Cloud-Optimized GeoTIFFs in EPSG:4326, named after their
south-west corner, e.g. N54E069, in a public AWS bucket. A whole tile is hundreds of
MB, so tiles are not downloaded: GDAL reads only the part inside the bbox over HTTP
(/vsicurl/), which is what the COG format is made for.
"""

from __future__ import annotations

import math
from pathlib import Path

from pipeline.download.raster import mosaic_to_bbox
from pipeline.publish import is_valid_raster

BASE_URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map"
NODATA = 0
VERSION = "ESA WorldCover 10 m 2021 v200, AWS bucket esa-worldcover"

# class code -> name (Product User Manual v2.0)
CLASSES = {
    10: "Tree cover",
    20: "Shrubland",
    30: "Grassland",
    40: "Cropland",
    50: "Built-up",
    60: "Bare / sparse vegetation",
    70: "Snow and ice",
    80: "Permanent water bodies",
    90: "Herbaceous wetland",
    95: "Mangroves",
    100: "Moss and lichen",
}


def tile_name(lat: int, lon: int) -> str:
    ns = f"N{lat:02d}" if lat >= 0 else f"S{-lat:02d}"
    ew = f"E{lon:03d}" if lon >= 0 else f"W{-lon:03d}"
    return ns + ew


def tile_names(bbox) -> list[str]:
    west, south, east, north = bbox
    lats = range(math.floor(south / 3) * 3, math.ceil(north / 3) * 3, 3)
    lons = range(math.floor(west / 3) * 3, math.ceil(east / 3) * 3, 3)
    return [tile_name(lat, lon) for lat in lats for lon in lons]


def tile_url(name: str) -> str:
    return f"{BASE_URL}/ESA_WorldCover_10m_2021_v200_{name}_Map.tif"


def fetch(bbox, out_dir: Path, tiles_dir: Path, *, force: bool = False, url_for=None) -> Path:
    out = out_dir / "worldcover.tif"
    if is_valid_raster(out) and not force:
        return out
    url_for = url_for or (lambda name: "/vsicurl/" + tile_url(name))
    return mosaic_to_bbox([url_for(n) for n in tile_names(bbox)], bbox, out, nodata=NODATA)
