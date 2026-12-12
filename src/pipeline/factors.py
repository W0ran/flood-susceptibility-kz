"""`factors` step (TG-19): conditioning factors on the common 30 m grid.

Input:  data/interim/<city>/*.tif   (aligned layers, see pipeline.align)
Output: data/processed/<city>/factors/<factor>.tif + factors.json + vif.csv

Factors
-------
terrain     elevation (m), slope (deg)
hydrology   flow accumulation (cells), TWI, HAND (m), distance to stream (m),
            drainage density (km/km2)
land use    land cover (ESA WorldCover class)
soil        clay and sand share 0-30 cm (depth-weighted mean of 0-5, 5-15, 15-30 cm)
climate     mean annual precipitation, March snow water equivalent (climatology)

Streams are derived from the DEM: a cell is a stream when its contributing area is
at least STREAM_AREA_KM2. OpenStreetMap rivers are not used yet, so "distance to
stream" and "drainage density" describe the DEM drainage network.

The VIF check uses continuous factors sampled inside the analysis area only
(land cover is categorical; climate layers are city-level, see CITY_LEVEL).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
from scipy import ndimage

from pipeline.paths import PROCESSED_DIR, interim_dir

STREAM_AREA_KM2 = 1.0  # contributing area that starts a stream
DENSITY_RADIUS_M = 1000.0  # window for drainage density
MIN_SLOPE_RAD = 0.001  # avoids ln(x / 0) in TWI on flat cells
VIF_SAMPLE = 20000
VIF_LIMIT = 10.0  # usual threshold; > 10 means strong collinearity
NODATA = -9999.0
D8 = (64, 128, 1, 2, 4, 8, 16, 32)  # pysheds dirmap: N NE E SE S SW W NW

SOIL_DEPTHS = (("0_5cm", 5.0), ("5_15cm", 10.0), ("15_30cm", 15.0))

UNITS = {
    "elevation": "m",
    "slope": "deg",
    "flow_accumulation": "cells",
    "twi": "ln(m)",
    "hand": "m",
    "dist_stream": "m",
    "drainage_density": "km/km2",
    "landcover": "ESA WorldCover class",
    "clay_0_30cm": "g/kg",
    "sand_0_30cm": "g/kg",
    "precip_annual": "mm",
    "swe_march": "mm",
}
# ~4 km climate cells are almost constant inside one city (VIF > 40 when included):
# they describe differences between cities, not inside a city, so they are kept
# as layers for the city comparison but left out of the within-city VIF check.
CITY_LEVEL = {"precip_annual", "swe_march"}
CONTINUOUS = [k for k in UNITS if k not in {"landcover", "flow_accumulation"} | CITY_LEVEL]


@dataclass
class Layer:
    data: np.ndarray  # float32, NaN = no data (uint8 for land cover, 0 = no data)
    profile: dict


def read_layer(path: Path) -> Layer:
    with rasterio.open(path) as src:
        arr = src.read(1)
        profile = src.profile.copy()
        if arr.dtype != np.uint8:
            arr = arr.astype("float32")
            if src.nodata is not None:
                arr[arr == src.nodata] = np.nan
    return Layer(arr, profile)


def cell_size(profile: dict) -> float:
    t = profile["transform"]
    if not np.isclose(abs(t.a), abs(t.e)):
        raise ValueError("factors need square cells")
    return float(abs(t.a))


# --- terrain ---------------------------------------------------------------


def slope_degrees(dem: np.ndarray, cell: float) -> np.ndarray:
    """Slope from central differences; NaN where the DEM or a neighbour is missing."""
    dzdy, dzdx = np.gradient(dem, cell)
    slope = np.degrees(np.arctan(np.hypot(dzdx, dzdy)))
    return slope.astype("float32")


# --- hydrology -------------------------------------------------------------


def flow_routing(dem_path: Path):
    """D8 flow direction and accumulation on a hydrologically conditioned DEM.

    Pits and depressions are filled and flats resolved before routing, so water
    always reaches the edge of the processing area.
    """
    if not hasattr(np, "in1d"):  # pysheds 0.5 still calls np.in1d (removed in NumPy 2.4)
        np.in1d = np.isin
    from pysheds.grid import Grid

    grid = Grid.from_raster(str(dem_path))
    dem = grid.read_raster(str(dem_path))
    conditioned = grid.resolve_flats(grid.fill_depressions(grid.fill_pits(dem)))
    fdir = grid.flowdir(conditioned, dirmap=D8)
    acc = grid.accumulation(fdir, dirmap=D8)
    return grid, dem, fdir, acc


def stream_mask(acc: np.ndarray, cell: float, area_km2: float = STREAM_AREA_KM2) -> np.ndarray:
    cells = area_km2 * 1e6 / (cell * cell)
    return np.asarray(acc) >= cells


def twi(acc: np.ndarray, slope_deg: np.ndarray, cell: float) -> np.ndarray:
    """Topographic Wetness Index ln(a / tan b), a = specific catchment area (m)."""
    a = (np.asarray(acc, dtype="float64") + 1.0) * cell
    tan_b = np.tan(np.maximum(np.radians(slope_deg.astype("float64")), MIN_SLOPE_RAD))
    out = np.log(a / tan_b).astype("float32")
    out[~np.isfinite(slope_deg)] = np.nan
    return out


def distance_to_stream(streams: np.ndarray, cell: float) -> np.ndarray:
    if not streams.any():
        raise ValueError("no stream cells: lower STREAM_AREA_KM2")
    return (ndimage.distance_transform_edt(~streams) * cell).astype("float32")


def drainage_density(streams: np.ndarray, cell: float, radius_m: float = DENSITY_RADIUS_M):
    """Stream length per area in a square window of side 2 * radius (km/km2)."""
    size = max(3, int(round(2 * radius_m / cell)) | 1)
    share = ndimage.uniform_filter(streams.astype("float32"), size=size, mode="nearest")
    # each stream cell contributes one cell length of channel
    return (share * (cell / 1000.0) / (cell / 1000.0) ** 2).astype("float32")


# --- soil ------------------------------------------------------------------


def depth_weighted(layers: dict[str, np.ndarray]) -> np.ndarray:
    total = sum(w for _, w in SOIL_DEPTHS)
    out = sum(layers[d] * w for d, w in SOIL_DEPTHS) / total
    return out.astype("float32")


# --- VIF -------------------------------------------------------------------


def vif(matrix: np.ndarray, names: list[str]) -> dict[str, float]:
    """Variance inflation factor of each column (rows with any NaN dropped)."""
    x = matrix[np.isfinite(matrix).all(axis=1)]
    keep = x.std(axis=0) > 0
    out = {n: float("nan") for n, k in zip(names, keep, strict=True) if not k}
    kept = [n for n, k in zip(names, keep, strict=True) if k]
    inv = np.linalg.pinv(np.corrcoef(x[:, keep], rowvar=False))
    for n, v in zip(kept, np.diag(inv), strict=True):
        out[n] = float(v)
    return out


def analysis_mask(settings, city_id: str, profile: dict) -> np.ndarray:
    from rasterio.features import geometry_mask

    from pipeline.aoi import city_aoi

    aoi = city_aoi(settings, city_id)
    shape = aoi[aoi["kind"] == "analysis"].to_crs(profile["crs"]).geometry.iloc[0]
    return geometry_mask(
        [shape],
        out_shape=(profile["height"], profile["width"]),
        transform=profile["transform"],
        invert=True,
    )


# --- run -------------------------------------------------------------------


def compute(src_dir: Path) -> tuple[dict[str, np.ndarray], dict, dict]:
    dem_path = src_dir / "dem.tif"
    dem = read_layer(dem_path)
    cell = cell_size(dem.profile)
    valid = np.isfinite(dem.data)

    out: dict[str, np.ndarray] = {"elevation": dem.data}
    out["slope"] = slope_degrees(dem.data, cell)

    grid, dem_r, fdir, acc_r = flow_routing(dem_path)
    acc = np.asarray(acc_r, dtype="float32")
    streams = stream_mask(acc, cell) & valid
    out["flow_accumulation"] = acc
    out["twi"] = twi(acc, out["slope"], cell)
    out["hand"], hand_info = hand_from(grid, dem_r, fdir, streams)
    out["dist_stream"] = distance_to_stream(streams, cell)
    out["drainage_density"] = drainage_density(streams, cell)

    out["landcover"] = read_layer(src_dir / "worldcover.tif").data
    for kind in ("clay", "sand"):
        parts = {d: read_layer(src_dir / f"soil_{kind}_{d}.tif").data for d, _ in SOIL_DEPTHS}
        out[f"{kind}_0_30cm"] = depth_weighted(parts)
    out["precip_annual"] = read_layer(src_dir / "climate_ppt_annual.tif").data
    out["swe_march"] = read_layer(src_dir / "climate_swe_march.tif").data

    for name, arr in out.items():
        if name != "landcover":
            arr[~valid] = np.nan
    params = {
        "stream_area_km2": STREAM_AREA_KM2,
        "density_radius_m": DENSITY_RADIUS_M,
        "min_slope_rad": MIN_SLOPE_RAD,
        "stream_cells": int(streams.sum()),
        "flow_routing": "pysheds D8 after fill_pits, fill_depressions, resolve_flats",
        "streams_from": "DEM (OSM rivers not used yet)",
        **hand_info,
    }
    return out, dem.profile, params


def hand_from(grid, dem, fdir, streams: np.ndarray) -> tuple[np.ndarray, dict]:
    """Height above the nearest stream cell along the D8 flow path (m).

    Two corrections, both counted in the returned info:
    * small negative values (a cell slightly below its stream in the raw DEM,
      because routing runs on the filled DEM) are set to 0;
    * cells whose flow path leaves the grid before reaching a stream get the
      height above the Euclidean-nearest stream cell instead.
    """
    from pysheds.view import Raster, ViewFinder

    vf = ViewFinder(affine=dem.affine, shape=dem.shape, crs=dem.crs, nodata=False)
    mask = Raster(streams, viewfinder=vf)
    hand = np.asarray(grid.compute_hand(fdir, dem, mask, dirmap=D8), dtype="float32")
    z = np.asarray(dem, dtype="float32").copy()
    z[z == dem.nodata] = np.nan
    valid = np.isfinite(z)
    negative = valid & np.isfinite(hand) & (hand < 0)
    hand[negative] = 0.0
    missing = valid & ~np.isfinite(hand)
    if missing.any():
        _, (ri, ci) = ndimage.distance_transform_edt(~streams, return_indices=True)
        hand[missing] = np.maximum(z[missing] - z[ri[missing], ci[missing]], 0.0)
    hand[~valid] = np.nan
    n = int(valid.sum()) or 1
    info = {
        "hand_negative_set_to_0_share": round(int(negative.sum()) / n, 4),
        "hand_euclidean_fill_share": round(int(missing.sum()) / n, 4),
    }
    return hand, info


def write_factors(out_dir: Path, layers: dict[str, np.ndarray], profile: dict) -> None:
    from pipeline.publish import write_raster

    out_dir.mkdir(parents=True, exist_ok=True)
    for name, arr in layers.items():
        p = profile.copy()
        p.update(
            driver="GTiff", count=1, compress="deflate", tiled=True, blockxsize=256, blockysize=256
        )
        if name == "landcover":
            p.update(dtype="uint8", nodata=0)
            data = arr
        else:
            p.update(dtype="float32", nodata=NODATA)
            data = np.where(np.isfinite(arr), arr, NODATA).astype("float32")
        write_raster(out_dir / f"{name}.tif", data, p)


def stats(arr: np.ndarray, mask: np.ndarray | None = None) -> dict:
    a = arr[mask] if mask is not None else arr
    a = a[np.isfinite(a)] if a.dtype != np.uint8 else a[a > 0]
    if a.size == 0:
        return {"valid_share": 0.0}
    return {
        "min": float(a.min()),
        "p50": float(np.median(a)),
        "max": float(a.max()),
        "mean": float(a.mean()),
        "valid_share": round(a.size / (mask.sum() if mask is not None else arr.size), 4),
    }


def run(settings, city_id: str, force: bool = False, **_) -> Path:
    city = settings.city(city_id)
    out_dir = PROCESSED_DIR / city.id / "factors"
    meta_path = out_dir / "factors.json"
    if meta_path.exists() and not force:
        print(f"{city.id}: factors exist ({out_dir}); use --force to rebuild")
        return out_dir

    layers, profile, params = compute(interim_dir(city.id))
    write_factors(out_dir, layers, profile)

    mask = analysis_mask(settings, city.id, profile)
    rng = np.random.default_rng(19)
    idx = np.flatnonzero(mask)
    idx = rng.choice(idx, size=min(VIF_SAMPLE, idx.size), replace=False)
    names = [n for n in CONTINUOUS]
    matrix = np.column_stack([layers[n].ravel()[idx] for n in names])
    vifs = vif(matrix, names)
    with open(out_dir / "vif.csv", "w", encoding="utf-8") as f:
        f.write("factor,vif,flag\n")
        for n in sorted(CITY_LEVEL):
            f.write(f"{n},,city_level\n")
        for n in names:
            v = vifs[n]
            flag = "constant" if not np.isfinite(v) else ("high" if v > VIF_LIMIT else "")
            f.write(f"{n},{v:.3f},{flag}\n")

    meta = {
        "task": "TG-19",
        "city": city.id,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "crs": str(profile["crs"]),
        "shape": [profile["height"], profile["width"]],
        "cell_m": cell_size(profile),
        "params": params,
        "units": UNITS,
        "stats_analysis_area": {n: stats(layers[n], mask) for n in layers},
        "vif": vifs,
        "vif_sample": int(idx.size),
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    high = [n for n in names if np.isfinite(vifs[n]) and vifs[n] > VIF_LIMIT]
    print(f"{city.id}: {len(layers)} factors -> {out_dir}; VIF > {VIF_LIMIT:g}: {high or 'none'}")
    return out_dir
