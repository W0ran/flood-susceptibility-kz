"""Candidate flood labels for spring 2024 from Sentinel-2 (TG-54 MVP prep).

Used where Sentinel-1 and GFM have no data (Petropavl: one S-1 scene, 17.04;
no GFM products). Input: data/raw/sentinel2/<city>/S2_<date>_<band>.tif cut to
the processing area, plus the factor grid (data/interim/<city>/worldcover.tif).

Per date, on the 30 m grid:
  clear  = SCL in {2 dark, 4 vegetation, 5 bare, 6 water, 7 unclassified}
           (clouds, shadows, cirrus, snow and saturated pixels are not clear)
  water  = clear and MNDWI > MNDWI_MIN and NDWI > 0 and NIR < NIR_MAX
           (the NIR limit keeps melting snow and ice out: they are bright in NIR)

Labels (uint8):  1 flood candidate   water on >= 1 clear date, not permanent water
                 0 not flooded       clear on >= MIN_CLEAR dates, never water
               255 unknown           everything else, and permanent water
Permanent water = ESA WorldCover 2021 class 80. JRC GSW was the planned mask, but
its hosts are not reachable from our environment; WorldCover is on the same grid.

These are candidate labels, not ground truth. A check against the one Sentinel-1
scene (17.04) is written to the metadata: VV < S1_VV_DB_MAX dB counts as water.

    python -m pipeline.labels_s2 --city petropavl          # local files
    python -m pipeline.labels_s2 --city kulsary --stac     # read from Planetary Computer
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

from pipeline.paths import PROCESSED_DIR, RAW_DIR, interim_dir

CLEAR_SCL = (2, 4, 5, 6, 7)
MNDWI_MIN = 0.0
NIR_MAX = 0.15  # reflectance
MIN_CLEAR = 2
PERMANENT_WATER_CLASS = 80
BOA_OFFSET = 1000  # L2A processing baseline >= 04.00 (all 2024 scenes)
S1_VV_DB_MAX = -18.0
FLOOD, DRY, UNKNOWN = 1, 0, 255


def to_grid(path, profile: dict, resampling: Resampling, dtype="float32") -> np.ndarray:
    out = np.zeros((profile["height"], profile["width"]), dtype=dtype)
    with rasterio.open(path) as src:
        reproject(
            source=rasterio.band(src, 1),
            destination=out,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_transform=profile["transform"],
            dst_crs=profile["crs"],
            dst_nodata=0,
            resampling=resampling,
        )
    return out


def reflectance(dn: np.ndarray) -> np.ndarray:
    r = (dn.astype("float32") - BOA_OFFSET) / 10000.0
    r[dn == 0] = np.nan
    return r


def water_on_date(green, nir, swir, scl) -> tuple[np.ndarray, np.ndarray]:
    """(clear, water) masks for one date from reflectances and the SCL class."""
    covered = np.isfinite(green) & np.isfinite(nir) & np.isfinite(swir)
    clear = covered & np.isin(scl, CLEAR_SCL)
    with np.errstate(invalid="ignore", divide="ignore"):
        mndwi = (green - swir) / (green + swir)
        ndwi = (green - nir) / (green + nir)
    water = clear & (mndwi > MNDWI_MIN) & (ndwi > 0) & (nir < NIR_MAX)
    return clear, water


def combine(clear_count, water_count, permanent) -> np.ndarray:
    labels = np.full(clear_count.shape, UNKNOWN, dtype="uint8")
    labels[(clear_count >= MIN_CLEAR) & (water_count == 0)] = DRY
    labels[water_count >= 1] = FLOOD
    labels[permanent] = UNKNOWN
    return labels


class LocalReader:
    """Bands from data/raw/sentinel2/<city>/S2_<date>_<band>.tif."""

    def __init__(self, city: str):
        self.folder = RAW_DIR / "sentinel2" / city
        self.source = f"local files in {self.folder}"

    def dates(self) -> list[str]:
        return dates_for(self.folder)

    def read(self, date: str, band: str, profile: dict, resampling: Resampling) -> np.ndarray:
        return to_grid(self.folder / f"S2_{date}_{band}.tif", profile, resampling)


class StacReader:
    """Bands straight from Planetary Computer COGs, mosaicked per date.

    Only the grid window is read, at the overview closest to 30 m, so nothing
    large is downloaded. Used for cities without local Sentinel-2 files.
    """

    API = "https://planetarycomputer.microsoft.com/api"

    def __init__(self, city: str, bbox, window, max_cloud: float = 60.0):
        import requests

        body = {
            "collections": ["sentinel-2-l2a"],
            "bbox": list(bbox),
            "datetime": f"{window[0]}/{window[1]}",
            "query": {"eo:cloud_cover": {"lt": max_cloud}},
            "limit": 200,
        }
        items = requests.post(f"{self.API}/stac/v1/search", json=body, timeout=60).json()
        token = requests.get(f"{self.API}/sas/v1/token/sentinel-2-l2a", timeout=60).json()
        self.token = token["token"]
        self.by_date: dict[str, list[dict]] = {}
        for f in items["features"]:
            d = f["properties"]["datetime"][:10].replace("-", "")
            self.by_date.setdefault(d, []).append(f)
        self.items = sorted(f["id"] for f in items["features"])
        self.source = f"Planetary Computer sentinel-2-l2a, cloud < {max_cloud:g}%"

    def dates(self) -> list[str]:
        return sorted(self.by_date)

    def read(self, date: str, band: str, profile: dict, resampling: Resampling) -> np.ndarray:
        out = np.zeros((profile["height"], profile["width"]), dtype="float32")
        for item in self.by_date[date]:
            href = item["assets"][band]["href"] + "?" + self.token
            part = to_grid("/vsicurl/" + href, profile, resampling)
            fill = (out == 0) & (part != 0)
            out[fill] = part[fill]
        return out


def dates_for(folder: Path) -> list[str]:
    found = {re.match(r"S2_(\d{8})_", p.name).group(1) for p in folder.glob("S2_*_B03.tif")}
    return sorted(found)


def s1_check(city: str, profile: dict, labels: np.ndarray, water_by_date: dict) -> dict:
    vv_path = RAW_DIR / "sentinel1" / city / "S1_20240417_vv.tif"
    if not vv_path.exists():
        return {"available": False}
    vv = to_grid(vv_path, profile, Resampling.average)
    with np.errstate(divide="ignore", invalid="ignore"):
        vv_db = np.where(vv > 0, 10 * np.log10(vv), np.nan)
    s1_water = vv_db < S1_VV_DB_MAX
    s1_seen = np.isfinite(vv_db)
    near = [d for d in water_by_date if d in ("20240416", "20240421")]
    s2_water_near = np.zeros(labels.shape, bool)
    for d in near:
        s2_water_near |= water_by_date[d]
    flood = (labels == FLOOD) & s1_seen
    dry = (labels == DRY) & s1_seen
    return {
        "available": True,
        "scene": "S1A 2024-04-17 RTC VV",
        "vv_db_max_for_water": S1_VV_DB_MAX,
        "s1_water_share_of_flood_labels": round(float(s1_water[flood].mean()), 4)
        if flood.any()
        else None,
        "s1_water_share_of_dry_labels": round(float(s1_water[dry].mean()), 4)
        if dry.any()
        else None,
        "s2_dates_near_17_04": near,
        "s1_water_share_of_s2_water_16_21_04": round(
            float(s1_water[s2_water_near & s1_seen].mean()), 4
        )
        if (s2_water_near & s1_seen).any()
        else None,
    }


def gfm_check(city: str, labels: np.ndarray) -> dict:
    """Agreement with the GFM labels (pipeline.labels_gfm) where both exist."""
    path = PROCESSED_DIR / city / "labels" / "gfm_flood_2024.tif"
    if not path.exists():
        return {"available": False}
    with rasterio.open(path) as src:
        gfm = src.read(1)
    out = {"available": True}
    for name, value in (("gfm_flood", FLOOD), ("gfm_dry", DRY)):
        m = gfm == value
        v = labels[m]
        out[name] = {
            "cells": int(m.sum()),
            "s2_flood_share": round(float((v == FLOOD).mean()), 4) if v.size else None,
            "s2_dry_share": round(float((v == DRY).mean()), 4) if v.size else None,
        }
    return out


def update_checks(city: str) -> dict:
    """Recompute the GFM check for existing S-2 labels and store it in the metadata."""
    out_dir = PROCESSED_DIR / city / "labels"
    with rasterio.open(out_dir / "s2_flood_2024.tif") as src:
        labels = src.read(1)
    meta_path = out_dir / "s2_flood_2024.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["gfm_check"] = gfm_check(city, labels)
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta["gfm_check"]


def run(city: str, reader=None, permanent: np.ndarray | None = None, profile=None) -> Path:
    if profile is None:
        with rasterio.open(interim_dir(city) / "worldcover.tif") as src:
            profile = src.profile.copy()
            permanent = src.read(1) == PERMANENT_WATER_CLASS
    reader = reader or LocalReader(city)
    dates = reader.dates()
    if not dates:
        raise SystemExit(f"no Sentinel-2 dates for {city} ({reader.source})")

    clear_count = np.zeros(permanent.shape, "uint8")
    water_count = np.zeros(permanent.shape, "uint8")
    per_date, water_by_date = {}, {}
    for d in dates:

        def band(name, res=Resampling.average, d=d):
            return reader.read(d, name, profile, res)

        green, nir, swir = (reflectance(band(b)) for b in ("B03", "B08", "B11"))
        scl = band("SCL", Resampling.mode).astype("uint8")
        clear, water = water_on_date(green, nir, swir, scl)
        clear_count += clear
        water_count += water
        water_by_date[d] = water
        per_date[d] = {
            "covered_share": round(float(np.isfinite(green).mean()), 4),
            "clear_share": round(float(clear.mean()), 4),
            "water_km2": round(float(water.sum()) * 0.0009, 2),
        }

    labels = combine(clear_count, water_count, permanent)
    out_dir = PROCESSED_DIR / city / "labels"
    out_dir.mkdir(parents=True, exist_ok=True)
    p = profile.copy()
    p.update(dtype="uint8", nodata=None, count=1, compress="deflate")
    target = out_dir / "s2_flood_2024.tif"
    from pipeline.publish import write_raster

    write_raster(target, labels, p)
    write_raster(out_dir / "s2_water_count_2024.tif", water_count, p)

    counts = {int(k): int(v) for k, v in zip(*np.unique(labels, return_counts=True), strict=True)}
    meta = {
        "task": "TG-54 (MVP labels)",
        "city": city,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "classes": {"1": "flood candidate", "0": "not flooded", "255": "unknown / permanent"},
        "rules": {
            "clear_scl": CLEAR_SCL,
            "mndwi_min": MNDWI_MIN,
            "nir_max": NIR_MAX,
            "min_clear_dates_for_dry": MIN_CLEAR,
            "permanent_water": "ESA WorldCover 2021 class 80 (JRC GSW not reachable)",
        },
        "source": reader.source,
        "stac_items": getattr(reader, "items", None),
        "dates": per_date,
        "cells": counts,
        "flood_km2": round(counts.get(FLOOD, 0) * 0.0009, 2),
        "dry_km2": round(counts.get(DRY, 0) * 0.0009, 2),
        "permanent_water_km2": round(float(permanent.sum()) * 0.0009, 2),
        "s1_check": s1_check(city, profile, labels, water_by_date),
        "gfm_check": gfm_check(city, labels),
        "note": "Candidate labels from optical imagery; not ground truth.",
    }
    (out_dir / "s2_flood_2024.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps({k: meta[k] for k in ("flood_km2", "dry_km2", "s1_check")}, indent=2))
    return target


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--city", required=True)
    parser.add_argument(
        "--stac", action="store_true", help="read Sentinel-2 from Planetary Computer"
    )
    parser.add_argument("--checks-only", action="store_true", help="only refresh the GFM check")
    args = parser.parse_args(argv)
    if args.checks_only:
        print(json.dumps(update_checks(args.city), indent=2))
        return
    if not args.stac:
        run(args.city)
        return
    from pipeline.aoi import aoi_bounds
    from pipeline.config import load_settings

    settings = load_settings()
    city = settings.city(args.city)
    bbox = aoi_bounds(settings, city.id, "processing")
    reader = StacReader(city.id, bbox, [str(d) for d in city.flood_window])
    run(city.id, reader)


if __name__ == "__main__":
    main()
