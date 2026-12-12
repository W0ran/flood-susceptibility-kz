"""Study areas (AOI) for every city.

Two polygons per city, both built from the city's urban bbox in its UTM zone:

* analysis   – urban bbox + analysis_buffer_km (5 km, or a per-city value): the city
               and its floodplain.
               Flood / non-flood points are sampled and maps are drawn here.
* processing – urban bbox + processing_buffer_km (20 km): a wider extent for
               terrain and hydrology (flow accumulation, HAND) so that rivers
               entering the analysis area are not cut at its edge.

Rectangles with rounded corners are used on purpose: they are simple to explain,
easy to reproduce and do not depend on administrative boundaries that change.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from pipeline.config import Settings
from pipeline.grid import utm_epsg
from pipeline.paths import AOI_DIR

KINDS = ("analysis", "processing")


def city_aoi(settings: Settings, city_id: str) -> gpd.GeoDataFrame:
    """Both study areas of one city in WGS 84, with attributes."""
    city = settings.city(city_id)
    epsg = utm_epsg(*city.center)
    urban = gpd.GeoSeries([box(*city.urban_bbox)], crs=4326).to_crs(epsg)

    rows = []
    for kind, buffer_km in (
        ("analysis", settings.analysis_buffer(city)),
        ("processing", settings.processing_buffer_km),
    ):
        # shapely directly: geopandas < 1.2 passes quad_segs twice
        shape = urban.iloc[0].buffer(buffer_km * 1000, quad_segs=8)
        rows.append(
            {
                "city": city.id,
                "name_en": city.name["en"],
                "name_ru": city.name["ru"],
                "name_kk": city.name["kk"],
                "region": city.region,
                "rivers": ", ".join(city.rivers),
                "kind": kind,
                "buffer_km": buffer_km,
                "utm_epsg": epsg,
                "area_km2": round(shape.area / 1e6, 1),
                "geometry": shape,
            }
        )
    return gpd.GeoDataFrame(rows, crs=epsg).to_crs(4326)


def all_aoi(settings: Settings) -> gpd.GeoDataFrame:
    frames = [city_aoi(settings, city_id) for city_id in settings.cities]
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=4326)


def aoi_bounds(settings: Settings, city_id: str, kind: str = "processing"):
    """WGS 84 bbox (west, south, east, north) of a city's study area."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    frame = city_aoi(settings, city_id)
    return tuple(float(v) for v in frame[frame.kind == kind].total_bounds)


def write_aoi(settings: Settings, out_dir: Path = AOI_DIR) -> tuple[Path, Path]:
    """Write all study areas to aoi.gpkg (for QGIS) and aoi.geojson (readable in GitHub)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    frame = all_aoi(settings)
    gpkg = out_dir / "aoi.gpkg"
    geojson = out_dir / "aoi.geojson"
    gpkg.unlink(missing_ok=True)
    frame.to_file(gpkg, layer="aoi", driver="GPKG")
    rounded = frame.copy()
    rounded["geometry"] = rounded.geometry.set_precision(1e-5)
    rounded.to_file(geojson, driver="GeoJSON")
    return gpkg, geojson


def run(settings: Settings, city_id: str, **_) -> None:
    """CLI step: the file always holds all cities, so it is rebuilt once per call."""
    gpkg, _geojson = write_aoi(settings)
    frame = city_aoi(settings, city_id)
    for row in frame.itertuples():
        print(f"{row.city}: {row.kind} area {row.area_km2} km2 (+{row.buffer_km:g} km)")
    print(f"  saved to {gpkg.parent}")
