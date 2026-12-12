"""Offline statistics for unchanged-threshold SAR / optical diagnostic exports."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio

from pipeline.inventory_diagnostics import bit_layers, save_json
from pipeline.inventory_review import compare_masks


def read(path):
    with rasterio.open(path) as src:
        return src.read()


def area(mask):
    return int(np.count_nonzero(mask)) * 0.0009


def counts_summary(values, domain):
    x = values[domain]
    return {
        "pixels": int(x.size),
        "min": int(x.min()) if x.size else None,
        "p25": float(np.percentile(x, 25)) if x.size else None,
        "median": float(np.median(x)) if x.size else None,
        "p75": float(np.percentile(x, 75)) if x.size else None,
        "max": int(x.max()) if x.size else None,
        "histogram": {
            str(int(k)): int(v) for k, v in zip(*np.unique(x, return_counts=True), strict=True)
        },
    }


def summarize_sar(folder, pilot):
    details = json.loads((folder / "sar_scenes.json").read_text())["scenes"]
    flags = read(folder / "sar_bits.tif")
    predictions = bit_layers(flags[0], len(details))
    support = bit_layers(flags[1], len(details))
    mask = read(pilot / "flood_mask.tif")[0]
    permanent = read(pilot / "permanent_water.tif")[0]
    # Atyrau support is 100%; the permanent-water raster records analysis AOI explicitly.
    inside = permanent != 255
    domain = inside & (permanent == 0)
    predictions &= domain[None, :, :]
    support &= domain[None, :, :]
    union = predictions.any(axis=0)
    if not np.array_equal(union, mask == 1):
        raise ValueError("Decomposed SAR union does not reproduce pilot02")
    scenes = []
    tracks = {}
    import datetime

    for info, positive, valid in zip(details, predictions, support, strict=True):
        date = (
            datetime.datetime.fromtimestamp(info["timestamp_ms"] / 1000, datetime.UTC)
            .date()
            .isoformat()
        )
        scenes.append(
            {
                **info,
                "date": date,
                "valid_area_km2": area(valid),
                "candidate_area_km2": area(positive),
                "candidate_share_valid": float(positive.sum() / valid.sum())
                if valid.any()
                else None,
                "unique_to_scene_km2": area(positive & (predictions.sum(axis=0) == 1)),
            }
        )
    track_positive = []
    track_support = []
    for track in sorted({p["track"] for p in details}):
        indices = [i for i, p in enumerate(details) if p["track"] == track]
        positives = predictions[indices].any(axis=0)
        valid = support[indices].any(axis=0)
        track_positive.append(positives)
        track_support.append(valid)
        tracks[track] = {
            "scene_count": len(indices),
            "valid_area_km2": area(valid),
            "candidate_area_km2": area(positives),
            "repeat_dates_histogram": counts_summary(predictions[indices].sum(axis=0), valid),
        }
    result = {
        "union_matches_pilot02_exactly": True,
        "union_area_km2": area(union),
        "scene_count": len(scenes),
        "scenes": sorted(scenes, key=lambda x: (x["date"], x["track"])),
        "tracks": tracks,
        "candidate_detection_count": counts_summary(predictions.sum(axis=0), union),
        "candidate_positive_track_count": counts_summary(np.sum(track_positive, axis=0), union),
        "candidate_supported_track_count": counts_summary(np.sum(track_support, axis=0), union),
        "single_scene_only_km2": area(predictions.sum(axis=0) == 1),
        "two_or_more_scenes_km2": area((predictions.sum(axis=0) >= 2) & union),
        "two_or_more_tracks_km2": area((np.sum(track_positive, axis=0) >= 2) & union),
        "maximum_single_scene_km2": max(s["candidate_area_km2"] for s in scenes),
    }
    result["union_over_largest_scene"] = (
        result["union_area_km2"] / result["maximum_single_scene_km2"]
    )
    save_json(folder / "sar_summary.json", result)
    return result


def select_controls(groups, inside, width=64):
    """Deterministic densest 1.92 km tile, nearest qualifying cell to its center."""
    sites = []
    for name, group in groups.items():
        rows, cols = np.nonzero(group & inside)
        if not len(rows):
            sites.append({"id": name, "status": "no_qualifying_pixels"})
            continue
        tilecols = int(np.ceil(inside.shape[1] / width))
        bins = (rows // width) * tilecols + cols // width
        tile = int(np.bincount(bins).argmax())
        ty, tx = divmod(tile, tilecols)
        select = bins == tile
        distances = (rows[select] - (ty + 0.5) * width) ** 2 + (
            cols[select] - (tx + 0.5) * width
        ) ** 2
        index = int(distances.argmin())
        sites.append(
            {
                "id": name,
                "status": "selected",
                "row": int(rows[select][index]),
                "col": int(cols[select][index]),
                "selection": (
                    "densest qualifying 1.92 km tile; nearest qualifying pixel to tile center"
                ),
                "qualifying_pixels_in_tile": int(select.sum()),
                "total_qualifying_pixels": int(len(rows)),
            }
        )
    return sites


def summarize_optical(folder, pilot):
    sar = read(pilot / "flood_mask.tif")[0]
    optical = read(folder / "optical_masks.tif")
    context = read(folder / "context.tif")
    cover, seasonality, occurrence = context
    inside = seasonality != 255
    permanent12 = inside & (seasonality == 12)
    permanent90 = inside & ((seasonality == 12) | (occurrence >= 90))
    counters = {
        name: read(folder / f"optical_counts_{name}.tif")
        for name in ("summer", "march", "event", "old_event")
    }
    result = {
        "variants": {},
        "observation_counts": {},
        "permanent_water": {
            "sar_policy_area_km2": area(permanent12),
            "optical_policy_area_km2": area(permanent90),
            "additional_exclusion_km2": area(permanent90 & ~permanent12),
            "sar_candidates_in_additional_exclusion_km2": area(
                (sar == 1) & permanent90 & ~permanent12
            ),
        },
    }
    for i, name in enumerate(("summer_new_event", "march_new_event", "summer_old_event")):
        mask = optical[i]
        result["variants"][name] = {
            "flood_pixels": int(np.sum(mask == 1)),
            "flood_area_km2": area(mask == 1),
            "non_flood_area_km2": area(mask == 0),
            "unknown_inside_km2": area((mask == 255) & inside),
            "valid_area_km2": area(np.isin(mask, [0, 1])),
            "vs_sar": compare_masks(sar, mask, inside),
        }
    for name, values in counters.items():
        result["observation_counts"][name] = {
            "valid_days": counts_summary(values[0], inside),
            "water_days": counts_summary(values[1], inside),
            "dry_days": counts_summary(values[2], inside),
        }
    reference_valid, reference_water, reference_dry = counters["summer"]
    eligible = (
        inside
        & (reference_valid >= 2)
        & (reference_water == 0)
        & (reference_dry / np.maximum(reference_valid, 1) >= 0.8)
    )
    ev_valid, ev_water, ev_dry = counters["event"]
    result["optical_gates"] = {
        "analysis_area_km2": area(inside),
        "dry_reference_eligible_km2": area(eligible),
        "eligible_non_permanent_km2": area(eligible & ~permanent90),
        "no_event_clear_observations_km2": area(inside & (ev_valid == 0)),
        "fewer_than_two_event_clear_days_km2": area(inside & (ev_valid < 2)),
        "water_at_least_one_day_before_reference_and_permanent_filters_km2": area(
            inside & (ev_water >= 1)
        ),
        "water_at_least_two_days_before_reference_and_permanent_filters_km2": area(
            inside & (ev_water >= 2)
        ),
        "water_one_day_eligible_km2": area(eligible & ~permanent90 & (ev_water == 1)),
        "water_two_plus_eligible_before_component_filter_km2": area(
            eligible & ~permanent90 & (ev_water >= 2)
        ),
        "water_two_plus_removed_by_dry_reference_km2": area(
            inside & (ev_water >= 2) & ~eligible & ~permanent90
        ),
        "water_two_plus_removed_by_permanent_policy_km2": area(
            inside & (ev_water >= 2) & permanent90
        ),
    }
    common = inside & np.isin(sar, [0, 1]) & np.isin(optical[0], [0, 1])
    result["landcover_context"] = {}
    labels = {
        10: "trees",
        20: "shrubland",
        30: "grassland",
        40: "cropland",
        50: "built_up",
        60: "bare_sparse",
        80: "permanent_water_2021",
        90: "wetland_2021",
    }
    for value in sorted(int(v) for v in np.unique(cover[inside])):
        group = inside & (cover == value)
        result["landcover_context"][str(value)] = {
            "name": labels.get(value, "other"),
            "area_km2": area(group),
            "sar_candidate_km2": area(group & (sar == 1)),
            "sar_candidate_fraction": float(np.sum(group & (sar == 1)) / group.sum())
            if group.any()
            else None,
            "sar_only_on_common_km2": area(group & common & (sar == 1) & (optical[0] == 0)),
            "both_flood_km2": area(group & common & (sar == 1) & (optical[0] == 1)),
            "sar_candidate_no_optical_water_days_km2": area(
                group & (sar == 1) & (ev_water == 0) & (ev_valid >= 3)
            ),
            "sar_candidate_repeated_optical_water_km2": area(group & (sar == 1) & (ev_water >= 2)),
        }
    groups = {
        "bare_sar_only": common & (cover == 60) & (sar == 1) & (optical[0] == 0),
        "cropland_sar_only": common & (cover == 40) & (sar == 1) & (optical[0] == 0),
        "agreement_water": common & (sar == 1) & (optical[0] == 1),
        "optical_only": common & (sar == 0) & (optical[0] == 1),
        "urban_non_flood": common & (cover == 50) & (sar == 0) & (optical[0] == 0),
        "bare_repeated_water": inside & (cover == 60) & (sar == 1) & (ev_water >= 2) & ~permanent90,
    }
    save_json(folder / "control_sites.json", select_controls(groups, inside))
    save_json(folder / "comparison_summary.json", result)
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["sar", "optical"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("pilot", type=Path)
    args = parser.parse_args()
    result = {"sar": summarize_sar, "optical": summarize_optical}[args.phase](
        args.folder, args.pilot
    )
    print(json.dumps(result, indent=2))
