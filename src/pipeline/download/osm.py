"""OpenStreetMap rivers, water bodies and buildings via the Overpass API (ODbL 1.0).

Saved as one GeoPackage per city with three layers:
  rivers    – waterway lines (river, stream, canal, drain, ditch)
  water     – water body polygons (natural=water, water=*, landuse=reservoir)
  buildings – building footprints (ways and multipolygon relations, with holes)

An Overpass answer is checked before it is cached: HTTP 200 with a "runtime error"
remark (timeout, out of memory) means the result is incomplete, so it is rejected
instead of being saved as an empty or partial layer. A legitimate empty area
returns an `elements` list with no remark and is still accepted.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from pipeline.download.http import TIMEOUT, session
from pipeline.publish import publishing

OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
WATERWAYS = ("river", "stream", "canal", "drain", "ditch")
LAYERS = ("rivers", "water", "buildings")
VERSION = "OpenStreetMap via Overpass API (snapshot at download time)"
TILE_DEG = 0.25  # Overpass query tile size
PAUSE_S = 30.0  # pause before the next round of mirrors, times the round number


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
        f'  relation["building"]["type"="multipolygon"]({b});\n'
        ");\n"
        "out tags geom;\n"
    )


def _coords(element) -> list[tuple[float, float]]:
    return [(p["lon"], p["lat"]) for p in element.get("geometry", [])]


def _is_water(tags: dict) -> bool:
    return tags.get("natural") == "water" or tags.get("landuse") == "reservoir"


class OverpassError(RuntimeError):
    """Overpass answered, but the result is incomplete or malformed."""


def check_answer(data) -> dict:
    """Raise OverpassError unless `data` is a complete Overpass JSON answer."""
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        raise OverpassError("Overpass answer has no 'elements' list")
    remark = str(data.get("remark") or "")
    if "error" in remark.lower():
        raise OverpassError(f"Overpass runtime error: {remark.strip()[:200]}")
    return data


def _multipolygon(el):
    """Polygon from a relation's outer members, with inner members cut out as holes."""
    rings = {"outer": [], "inner": []}
    for m in el.get("members", []):
        if m.get("role") in rings and len(m.get("geometry", [])) >= 2:
            rings[m["role"]].append(LineString(_coords(m)))
    if not rings["outer"]:
        return None
    shell = unary_union(list(polygonize(unary_union(rings["outer"]))))
    if shell.is_empty:
        return None
    if rings["inner"]:
        shell = shell.difference(unary_union(list(polygonize(unary_union(rings["inner"])))))
    return shell


def to_layers(data: dict) -> dict[str, gpd.GeoDataFrame]:
    """Convert an Overpass JSON answer (with 'out geom') to three GeoDataFrames."""
    rows: dict[str, list[dict]] = {name: [] for name in LAYERS}
    relation_parts: set[int] = set()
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
                        "way": True,
                    }
                )
        elif el["type"] == "relation" and (_is_water(tags) or "building" in tags):
            shape = _multipolygon(el)
            if shape is None:
                continue
            if "building" in tags:
                relation_parts.update(
                    m["ref"] for m in el.get("members", []) if m.get("type") == "way"
                )
                rows["buildings"].append(
                    {"osm_id": el["id"], "building": tags["building"], "geometry": shape}
                )
            else:
                rows["water"].append(
                    {
                        "osm_id": el["id"],
                        "water": tags.get("water", "relation"),
                        "name": tags.get("name"),
                        "geometry": shape,
                    }
                )

    # a way tagged building that is also a member of a building relation would be
    # drawn twice (the relation already covers it)
    rows["buildings"] = [
        r for r in rows["buildings"] if not (r["osm_id"] in relation_parts and r.get("way"))
    ]
    for r in rows["buildings"]:
        r.pop("way", None)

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


def query_overpass(query: str, http=None, rounds: int = 3, pause_s: float | None = None) -> dict:
    """Ask each mirror in turn; repeat the round with a growing pause if all fail.

    An answer that is not JSON (an HTML error page) or carries a runtime-error
    remark counts as a failure, so nothing incomplete is returned.
    """
    http = http or session()
    pause_s = PAUSE_S if pause_s is None else pause_s
    last_error = None
    for attempt in range(rounds):
        for url in OVERPASS_URLS:
            try:
                response = http.post(url, data={"data": query}, timeout=TIMEOUT)
                response.raise_for_status()
                try:
                    data = response.json()
                except ValueError as exc:
                    raise OverpassError(f"{url}: answer is not JSON") from exc
                return check_answer(data)
            except Exception as exc:  # try the next mirror
                last_error = exc
        if attempt + 1 < rounds:
            time.sleep(pause_s * (attempt + 1))
    raise RuntimeError(f"All Overpass mirrors failed: {last_error}")


def split_bbox(bbox, max_deg: float = TILE_DEG) -> list[tuple[float, float, float, float]]:
    """Cut a bbox into tiles of at most max_deg x max_deg degrees."""
    west, south, east, north = bbox
    nx = max(1, math.ceil((east - west) / max_deg))
    ny = max(1, math.ceil((north - south) / max_deg))
    dx, dy = (east - west) / nx, (north - south) / ny
    return [
        (west + i * dx, south + j * dy, west + (i + 1) * dx, south + (j + 1) * dy)
        for j in range(ny)
        for i in range(nx)
    ]


def merge_answers(answers: list[dict]) -> dict:
    """Join tile answers; an object that crosses tiles is kept once."""
    seen: set[tuple[str, int]] = set()
    elements = []
    for answer in answers:
        for el in answer["elements"]:
            key = (el["type"], el["id"])
            if key not in seen:
                seen.add(key)
                elements.append(el)
    return {"elements": elements}


def _has_layers(path: Path) -> bool:
    try:
        import pyogrio

        return {name for name, _ in pyogrio.list_layers(path)} >= set(LAYERS)
    except Exception:
        return False


def write_layers(layers: dict[str, gpd.GeoDataFrame], path: Path) -> Path:
    with publishing(path, check=_has_layers) as tmp:
        for name in LAYERS:
            layers[name].to_file(tmp, layer=name, driver="GPKG")
    return path


def fetch(bbox, out_dir: Path, tiles_dir: Path, *, force: bool = False, http=None) -> Path:
    out = out_dir / "osm.gpkg"
    if _has_layers(out) and not force:
        return out
    cache = tiles_dir / "osm_{:.3f}_{:.3f}_{:.3f}_{:.3f}.json".format(*bbox)
    data = None
    if cache.exists() and not force:
        try:
            data = check_answer(json.loads(cache.read_text(encoding="utf-8")))
        except (ValueError, OverpassError):
            data = None  # broken or incomplete cache: ask Overpass again
    if data is None:
        # a whole processing area (about 1 x 0.6 degrees) is too heavy for public
        # Overpass servers, so it is asked tile by tile and merged
        answers = [query_overpass(build_query(tile), http=http) for tile in split_bbox(bbox)]
        data = merge_answers(answers)
        with publishing(cache) as tmp:
            tmp.write_text(json.dumps(data), encoding="utf-8")
    return write_layers(to_layers(data), out)
