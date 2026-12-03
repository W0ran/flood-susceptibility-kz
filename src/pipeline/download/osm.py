"""OpenStreetMap rivers, water bodies and buildings via the Overpass API (ODbL 1.0).

Saved as one GeoPackage per city with three layers:
  rivers    – waterway lines (river, stream, canal, drain, ditch)
  water     – water body polygons (natural=water, water=*, landuse=reservoir)
  buildings – building footprints
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from pipeline.download.http import TIMEOUT, session

OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
WATERWAYS = ("river", "stream", "canal", "drain", "ditch")
LAYERS = ("rivers", "water", "buildings")


def build_query(bbox, timeout_s: int = 300) -> str:
    west, south, east, north = bbox
    b = f"{south},{west},{north},{east}"  # Overpass order: S, W, N, E
    ww = "|".join(WATERWAYS)
    return (
        f"[out:json][timeout:{timeout_s}];\n"
        "(\n"
        f'  way["waterway"~"^({ww})$"]({b});\n'
        f'  way["natural"="water"]({b});\n'
        f'  way["landuse"="reservoir"]({b});\n'
        f'  relation["natural"="water"]({b});\n'
        f'  way["building"]({b});\n'
        ");\n"
        "out tags geom;\n"
    )


def _coords(element) -> list[tuple[float, float]]:
    return [(p["lon"], p["lat"]) for p in element.get("geometry", [])]


def _is_water(tags: dict) -> bool:
    return tags.get("natural") == "water" or tags.get("landuse") == "reservoir"


def to_layers(data: dict) -> dict[str, gpd.GeoDataFrame]:
    """Convert an Overpass JSON answer (with 'out geom') to three GeoDataFrames."""
    rows: dict[str, list[dict]] = {name: [] for name in LAYERS}
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "way":
            coords = _coords(el)
            if len(coords) < 2:
                continue
            closed = len(coords) >= 4 and coords[0] == coords[-1]
            if tags.get("waterway") in WATERWAYS:
                rows["rivers"].append(
                    {
                        "osm_id": el["id"],
                        "waterway": tags["waterway"],
                        "name": tags.get("name"),
                        "geometry": LineString(coords),
                    }
                )
            elif _is_water(tags) and closed:
                rows["water"].append(
                    {
                        "osm_id": el["id"],
                        "water": tags.get("water", tags.get("landuse")),
                        "name": tags.get("name"),
                        "geometry": Polygon(coords),
                    }
                )
            elif "building" in tags and closed:
                rows["buildings"].append(
                    {
                        "osm_id": el["id"],
                        "building": tags["building"],
                        "geometry": Polygon(coords),
                    }
                )
        elif el["type"] == "relation" and _is_water(tags):
            # multipolygon: build rings from outer members, cut holes with inner members
            outer = [
                LineString(_coords(m))
                for m in el.get("members", [])
                if m.get("role") == "outer" and len(m.get("geometry", [])) >= 2
            ]
            inner = [
                LineString(_coords(m))
                for m in el.get("members", [])
                if m.get("role") == "inner" and len(m.get("geometry", [])) >= 2
            ]
            shell = unary_union(list(polygonize(unary_union(outer)))) if outer else None
            if shell is None or shell.is_empty:
                continue
            if inner:
                shell = shell.difference(unary_union(list(polygonize(unary_union(inner)))))
            rows["water"].append(
                {
                    "osm_id": el["id"],
                    "water": tags.get("water", "relation"),
                    "name": tags.get("name"),
                    "geometry": shell,
                }
            )

    layers = {}
    for name, items in rows.items():
        frame = (
            gpd.GeoDataFrame(items, geometry="geometry", crs=4326)
            if items
            else (gpd.GeoDataFrame({"osm_id": []}, geometry=gpd.GeoSeries([], crs=4326)))
        )
        if name != "rivers" and len(frame):
            frame["geometry"] = frame.geometry.make_valid()
        layers[name] = frame
    return layers


def query_overpass(query: str, http=None) -> dict:
    http = http or session()
    last_error = None
    for url in OVERPASS_URLS:
        try:
            response = http.post(url, data={"data": query}, timeout=TIMEOUT)
            response.raise_for_status()
            return response.json()
        except Exception as exc:  # try the next mirror
            last_error = exc
    raise RuntimeError(f"All Overpass mirrors failed: {last_error}")


def write_layers(layers: dict[str, gpd.GeoDataFrame], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    for name in LAYERS:
        layers[name].to_file(path, layer=name, driver="GPKG")
    return path


def fetch(bbox, out_dir: Path, tiles_dir: Path, *, force: bool = False, http=None) -> Path:
    out = out_dir / "osm.gpkg"
    if out.exists() and not force:
        return out
    cache = tiles_dir / "osm_{:.3f}_{:.3f}_{:.3f}_{:.3f}.json".format(*bbox)
    if cache.exists() and not force:
        data = json.loads(cache.read_text(encoding="utf-8"))
    else:
        data = query_overpass(build_query(bbox), http=http)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data), encoding="utf-8")
    return write_layers(to_layers(data), out)
