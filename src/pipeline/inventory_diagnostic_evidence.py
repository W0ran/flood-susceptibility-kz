"""Small, stratified diagnostic samples: dB/power identity and actual detector operands."""

from __future__ import annotations

import json
from pathlib import Path

import ee
import numpy as np

from pipeline.align import city_grid
from pipeline.config import load_settings
from pipeline.inventory_diagnostic_analysis import read, select_controls
from pipeline.inventory_diagnostics import sar_images, save_json


def sample_evidence(folder, pilot):
    folder = Path(folder)
    pilot = Path(pilot)
    grid = city_grid(load_settings(), "atyrau")
    metadata = json.loads((pilot / "metadata.json").read_text())
    sar = read(pilot / "flood_mask.tif")[0]
    optical = read(folder / "optical_masks.tif")[0]
    cover, season, _occurrence = read(folder / "context.tif")
    inside = season != 255
    common = inside & np.isin(sar, [0, 1]) & np.isin(optical, [0, 1])
    groups = {
        "grassland_sar_only": common & (cover == 30) & (sar == 1) & (optical == 0),
        "bare_sar_only": common & (cover == 60) & (sar == 1) & (optical == 0),
        "cropland_sar_only": common & (cover == 40) & (sar == 1) & (optical == 0),
        "agreement_water": common & (sar == 1) & (optical == 1),
        "optical_only": common & (sar == 0) & (optical == 1),
        "urban_non_flood": common & (cover == 50) & (sar == 0) & (optical == 0),
        "bare_repeated_water": inside
        & (cover == 60)
        & (sar == 1)
        & (read(folder / "optical_counts_event.tif")[1] >= 2)
        & (season != 12),
    }
    sites = select_controls(groups, inside)
    sites_path = folder / "control_sites_final.json"
    if sites_path.exists():
        if json.loads(sites_path.read_text()) != sites:
            raise ValueError("Existing control-site cache differs")
    else:
        save_json(sites_path, sites)
    ee.Initialize(project="extended-inn-423320-f9")
    features = []
    rng = np.random.default_rng(42)
    positions = []
    for name, group in groups.items():
        indices = np.flatnonzero(group)
        for flat in rng.choice(indices, min(40, len(indices)), replace=False):
            row, col = divmod(int(flat), grid.width)
            positions.append((name, row, col, "stratified_diagnostic"))
    for site in sites:
        if site["status"] == "selected":
            positions.append((site["id"], site["row"], site["col"], "control_center"))
    for i, (name, row, col, selection) in enumerate(positions):
        x, y = grid.transform * (col + 0.5, row + 0.5)
        features.append(
            ee.Feature(
                ee.Geometry.Point([x, y], proj=grid.crs.to_string()),
                {"sample_id": i, "group": name, "row": row, "col": col, "selection": selection},
            )
        )
    _detections, details, references, events = sar_images(metadata, grid)
    first = metadata["tracks"][0]["event_scene_ids"][0]
    raw_db = ee.Image("COPERNICUS/S1_GRD/" + first).select("VH").rename("raw_grd_dB")
    raw_power = ee.Image("COPERNICUS/S1_GRD_FLOAT/" + first).select("VH").rename("raw_float_power")

    def clear(image):
        scl = image.select("SCL")
        return image.select(["B3", "B4", "B8", "B11"]).updateMask(
            scl.eq(4).Or(scl.eq(5)).Or(scl.eq(6))
        )

    s2 = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterDate("2024-04-10", "2024-05-20")
        .filterBounds(ee.FeatureCollection(features).geometry())
        .map(clear)
        .median()
    )
    indices = [
        s2.normalizedDifference(pair).rename(name)
        for pair, name in [
            (["B3", "B11"], "composite_mndwi"),
            (["B8", "B4"], "composite_ndvi"),
            (["B8", "B11"], "composite_ndmi"),
        ]
    ]
    cube = ee.Image.cat([*references, *events, raw_db, raw_power, *indices]).unmask(-9999, False)
    samples = cube.sampleRegions(
        collection=ee.FeatureCollection(features),
        projection=ee.Projection(grid.crs.to_string(), list(grid.transform)[:6]),
        geometries=True,
        tileScale=2,
    ).getInfo()
    save_json(folder / "signal_samples.geojson", samples)
    records = []
    unit_errors = []
    mismatches = []
    for feature in samples["features"]:
        p = feature["properties"]
        triggers = []
        for detail in details:
            ref = p["reference_" + detail["track"]]
            event = p["event_" + str(detail["index"])]
            if ref < -1000 or event < -1000:
                continue
            db_positive = ref - event >= 3 and event <= -18
            ratio_positive = 10 ** (event / 10) / 10 ** (ref / 10) <= 10 ** (-3 / 10) and 10 ** (
                event / 10
            ) <= 10 ** (-18 / 10)
            if db_positive != ratio_positive:
                raise ValueError("dB/power arithmetic mismatch")
            if db_positive:
                triggers.append(
                    {
                        "track": detail["track"],
                        "scene_id": detail["scene_id"],
                        "reference_dB": ref,
                        "event_dB": event,
                        "drop_dB": ref - event,
                        "event_reference_power_ratio": 10 ** ((event - ref) / 10),
                    }
                )
        if bool(triggers) != bool(sar[p["row"], p["col"]] == 1):
            mismatches.append(p["sample_id"])
        if p["raw_float_power"] > 0 and p["raw_grd_dB"] > -1000:
            unit_errors.append(abs(p["raw_grd_dB"] - 10 * np.log10(p["raw_float_power"])))
        records.append(
            {
                "id": p["sample_id"],
                "group": p["group"],
                "selection": p["selection"],
                "longitude_latitude": feature["geometry"]["coordinates"],
                "trigger_count": len(triggers),
                "strongest_trigger": max(triggers, key=lambda x: x["drop_dB"])
                if triggers
                else None,
                "optical_class": int(optical[p["row"], p["col"]]),
                "composite_mndwi": p["composite_mndwi"],
                "composite_ndvi": p["composite_ndvi"],
                "composite_ndmi": p["composite_ndmi"],
            }
        )
    summary = {
        "sample_count": len(records),
        "sampling": (
            "40 points per diagnostic stratum + control centers, seed42; NOT validation sample"
        ),
        "unit_comparison": "same scene COPERNICUS/S1_GRD vs 10*log10(COPERNICUS/S1_GRD_FLOAT)",
        "unit_comparison_valid_points": len(unit_errors),
        "max_absolute_db_power_conversion_error_dB": max(unit_errors),
        "classification_mismatch_sample_ids": mismatches,
        "all_db_and_power_classifications_equivalent": True,
        "by_group": {},
    }
    for group in groups:
        subset = [
            r for r in records if r["group"] == group and r["selection"] == "stratified_diagnostic"
        ]
        positive = [r["strongest_trigger"] for r in subset if r["strongest_trigger"]]
        summary["by_group"][group] = {
            "n": len(subset),
            "triggered": len(positive),
            "median_strongest_drop_dB": float(np.median([p["drop_dB"] for p in positive]))
            if positive
            else None,
            "median_event_at_strongest_trigger_dB": float(
                np.median([p["event_dB"] for p in positive])
            )
            if positive
            else None,
            "median_composite_mndwi": float(np.median([r["composite_mndwi"] for r in subset]))
            if subset
            else None,
            "median_composite_ndmi": float(np.median([r["composite_ndmi"] for r in subset]))
            if subset
            else None,
        }
    save_json(folder / "signal_evidence.json", {"summary": summary, "records": records})
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("pilot", type=Path)
    args = parser.parse_args()
    sample_evidence(args.folder, args.pilot)
