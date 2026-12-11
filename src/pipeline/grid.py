"""The common raster grid: every factor layer of a city shares CRS, cell size and extent."""

from __future__ import annotations

import math
from dataclasses import dataclass

from pyproj import CRS, Transformer
from rasterio.transform import Affine

from pipeline.config import BBox, check_bbox


def utm_epsg(lon: float, lat: float) -> int:
    """EPSG code of the WGS 84 / UTM zone that contains the point."""
    if not (-180 <= lon <= 180 and -80 <= lat <= 84):
        raise ValueError("point is outside the UTM range")
    zone = min(int((lon + 180) // 6) + 1, 60)
    return (32600 if lat >= 0 else 32700) + zone


@dataclass(frozen=True)
class Grid:
    crs: CRS
    transform: Affine
    width: int
    height: int

    @property
    def resolution(self) -> float:
        return self.transform.a

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        left, top = self.transform.c, self.transform.f
        return (
            left,
            top - self.height * self.resolution,
            left + self.width * self.resolution,
            top,
        )

    def profile(self, dtype: str = "float32", nodata: float = -9999.0) -> dict:
        """Rasterio profile for writing a single-band GeoTIFF on this grid."""
        return {
            "driver": "GTiff",
            "crs": self.crs,
            "transform": self.transform,
            "width": self.width,
            "height": self.height,
            "count": 1,
            "dtype": dtype,
            "nodata": nodata,
            "compress": "deflate",
            "tiled": True,
            "blockxsize": 256,
            "blockysize": 256,
        }


def grid_for_bbox(bbox: BBox, resolution_m: float, epsg: int | None = None) -> Grid:
    """Grid in UTM covering a WGS 84 bbox; edges snap to multiples of the resolution.

    Snapping means two runs (or two layers) always produce exactly the same cells.
    """
    west, south, east, north = check_bbox(bbox)
    if resolution_m <= 0:
        raise ValueError("resolution must be positive")
    if epsg is None:
        epsg = utm_epsg((west + east) / 2, (south + north) / 2)
    crs = CRS.from_epsg(epsg)
    to_utm = Transformer.from_crs(4326, crs, always_xy=True)

    # Project the densified bbox edge, not only corners: UTM bends lines of longitude.
    xs, ys = [], []
    steps = 20
    for i in range(steps + 1):
        t = i / steps
        for lon, lat in (
            (west + t * (east - west), south),
            (west + t * (east - west), north),
            (west, south + t * (north - south)),
            (east, south + t * (north - south)),
        ):
            x, y = to_utm.transform(lon, lat)
            xs.append(x)
            ys.append(y)

    r = resolution_m
    left = math.floor(min(xs) / r) * r
    right = math.ceil(max(xs) / r) * r
    bottom = math.floor(min(ys) / r) * r
    top = math.ceil(max(ys) / r) * r
    width = int(round((right - left) / r))
    height = int(round((top - bottom) / r))
    return Grid(crs=crs, transform=Affine(r, 0, left, 0, -r, top), width=width, height=height)
