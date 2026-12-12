"""Candidate flood labels for spring 2024 from Copernicus GFM (TG-54 MVP prep).

Input: data/raw/gfm/<city>/gfm_<city>_<datetime>.zip, one per Sentinel-1 scene
(whole Equi7 tiles, 20 m). Output on the factor grid (data/interim/<city>):

  data/processed/<city>/labels/gfm_flood_2024.tif   uint8 0/1/255
  data/processed/<city>/labels/gfm_flood_2024.json  rules, scenes, areas

Per scene a cell is *observed* when ENSEMBLE_FLOOD is 0 or 1, EXCLAYER is 0
(not excluded) and REFERENCE_WATER is 0 (codes 1-2 = permanent/seasonal water),
the same eligibility as pipeline.gfm_reference.usable_gfm_labels (TG-20).
Across scenes:
  1 flood candidate  flooded in >= 1 observed scene
  0 not flooded      observed in >= MIN_OBSERVED scenes and never flooded
255 unknown          everything else (never "not flooded" by default)

GFM is a reference product, not ground truth.

    python -m pipeline.labels_gfm --city kulsary
"""

from __future__ import annotations

import argparse
import json
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

from pipeline.paths import PROCESSED_DIR, RAW_DIR, interim_dir

MIN_OBSERVED = 2
LAYERS = ("ENSEMBLE_FLOOD", "ENSEMBLE_EXCLAYER", "REFERENCE_WATER")
FLOOD, DRY, UNKNOWN = 1, 0, 255


def tile_layers(zip_path: Path) -> dict[str, dict[str, str]]:
    """{tile code: {layer: member name}}; a scene zip can hold several Equi7 tiles."""
    names = sorted(set(zipfile.ZipFile(zip_path).namelist()))
    tiles: dict[str, dict[str, str]] = {}
    for n in names:
        if not n.endswith(".tif"):
            continue
        m = re.search(r"(E\d{3}N\d{3}T\d)", n)
        layer = next((lay for lay in LAYERS if lay in n), None)
        if m and layer:
            tiles.setdefault(m.group(1), {})[layer] = n
    complete = {t: v for t, v in tiles.items() if len(v) == len(LAYERS)}
    if not complete:
        raise ValueError(f"{zip_path.name}: no tile with all of {LAYERS}")
    return complete


def to_grid(vsi: str, profile: dict) -> np.ndarray:
    out = np.full((profile["height"], profile["width"]), 255, dtype="uint8")
    with rasterio.open(vsi) as src:
        reproject(
            source=rasterio.band(src, 1),
            destination=out,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata if src.nodata is not None else 255,
            dst_transform=profile["transform"],
            dst_crs=profile["crs"],
            dst_nodata=255,
            resampling=Resampling.nearest,
        )
    return out


def scene_masks(flood, exclusion, reference) -> tuple[np.ndarray, np.ndarray]:
    """(observed, flooded) for one scene on the city grid."""
    observed = np.isin(flood, (0, 1)) & (exclusion == 0) & (reference == 0)
    return observed, observed & (flood == 1)


def combine(observed_count, flood_count) -> np.ndarray:
    labels = np.full(observed_count.shape, UNKNOWN, dtype="uint8")
    labels[(observed_count >= MIN_OBSERVED) & (flood_count == 0)] = DRY
    labels[flood_count >= 1] = FLOOD
    return labels


def run(city: str) -> Path:
    with rasterio.open(interim_dir(city) / "worldcover.tif") as src:
        profile = src.profile.copy()
    zips = sorted((RAW_DIR / "gfm" / city).glob(f"gfm_{city}_*.zip"))
    if not zips:
        raise SystemExit(f"no GFM zips for {city}")

    shape = (profile["height"], profile["width"])
    observed_count = np.zeros(shape, "uint8")
    flood_count = np.zeros(shape, "uint8")
    scenes = {}
    for z in zips:
        stamp = re.search(r"_(\d{8}T\d{4})\.zip$", z.name).group(1)
        observed = np.zeros(shape, bool)
        flooded = np.zeros(shape, bool)
        for names in tile_layers(z).values():
            arrays = [to_grid(f"/vsizip/{z}/{names[layer]}", profile) for layer in LAYERS]
            obs, fl = scene_masks(*arrays)
            observed |= obs
            flooded |= fl
        observed_count += observed
        flood_count += flooded
        scenes[stamp] = {
            "observed_share": round(float(observed.mean()), 4),
            "flood_km2": round(float(flooded.sum()) * 0.0009, 2),
        }

    labels = combine(observed_count, flood_count)
    out_dir = PROCESSED_DIR / city / "labels"
    p = profile.copy()
    p.update(dtype="uint8", nodata=None, count=1, compress="deflate")
    from pipeline.publish import write_raster

    target = out_dir / "gfm_flood_2024.tif"
    write_raster(target, labels, p)
    counts = {int(k): int(v) for k, v in zip(*np.unique(labels, return_counts=True), strict=True)}
    meta = {
        "task": "TG-54 (MVP labels)",
        "city": city,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": "Copernicus GFM per-scene products (ENSEMBLE_FLOOD, EXCLAYER, REFERENCE_WATER)",
        "rules": {"min_observed_for_dry": MIN_OBSERVED, "resampling": "nearest 20 m -> 30 m"},
        "scenes": scenes,
        "cells": counts,
        "flood_km2": round(counts.get(FLOOD, 0) * 0.0009, 2),
        "dry_km2": round(counts.get(DRY, 0) * 0.0009, 2),
        "note": "Reference product, not ground truth.",
    }
    (out_dir / "gfm_flood_2024.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"{city}: {len(zips)} scenes, flood {meta['flood_km2']} km2, dry {meta['dry_km2']} km2")
    return target


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--city", required=True)
    run(parser.parse_args(argv).city)


if __name__ == "__main__":
    main()
