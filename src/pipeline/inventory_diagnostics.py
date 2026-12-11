"""Atyrau diagnostic experiments; no calibration, model fitting or inventory overwrite."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

import ee
import numpy as np
from rasterio.io import MemoryFile
from shapely.geometry import mapping

from pipeline.align import city_grid
from pipeline.config import load_settings
from pipeline.flood_inventory import make_detector, smooth_image
from pipeline.flood_optical import build_optical_mask, observation_stats
from pipeline.inventory import analysis_domain


def save_json(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)


def file_hashes(folder):
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def export_image(image, path, grid, inside, *, dtype="uint8", nodata=255):
    """Exact-grid diagnostic download; native dtype, exclusive output, bounded request size."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    params = {
        "crs": grid.crs.to_string(),
        "crs_transform": list(grid.transform)[:6],
        "dimensions": [grid.width, grid.height],
        "format": "GEO_TIFF",
    }
    print("Downloading", path.name, flush=True)
    url = image.getDownloadURL(params)
    with urlopen(url, timeout=300) as response:
        content = response.read()
    with MemoryFile(content) as memory, memory.open() as src:
        if (
            src.crs != grid.crs
            or src.transform != grid.transform
            or (src.width, src.height) != (grid.width, grid.height)
        ):
            raise ValueError("Diagnostic grid mismatch")
        data = src.read().astype(dtype)
    data[:, ~inside] = 0 if nodata is None else nodata
    profile = grid.profile(dtype=dtype, nodata=nodata)
    profile["count"] = data.shape[0]
    with MemoryFile() as memory:
        with memory.open(**profile) as dst:
            dst.write(data)
        payload = memory.read()
    with path.open("xb") as stream:
        stream.write(payload)
    return data


def sar_images(metadata, grid):
    """Reconstruct only the exact pilot scene IDs, using the original detector."""
    images, details, references, events = [], [], [], []
    for track in metadata["tracks"]:

        def collection(ids):
            return ee.ImageCollection.fromImages(
                [ee.Image("COPERNICUS/S1_GRD/" + ident).select("VH") for ident in ids]
            )

        def smooth(image):
            return smooth_image(image, grid.crs.to_string(), crs_transform=list(grid.transform)[:6])

        pre = collection(track["reference_scene_ids"]).map(smooth)
        reference = pre.median().updateMask(pre.count().gte(2))
        tag = ("A" if track["direction"] == "ASCENDING" else "D") + str(track["orbit"])
        references.append(reference.rename("reference_" + tag))
        pairs = sorted(zip(track["event_times_ms"], track["event_scene_ids"], strict=True))
        for timestamp, ident in pairs:
            event = smooth(ee.Image("COPERNICUS/S1_GRD/" + ident).select("VH"))
            detection = make_detector(reference)(event)
            details.append(
                {
                    "index": len(images),
                    "track": tag,
                    "timestamp_ms": timestamp,
                    "scene_id": ident,
                    "reference_images": len(track["reference_scene_ids"]),
                }
            )
            images.append(detection)
            events.append(event.rename("event_" + str(len(events))))
    return images, details, references, events


def bit_layers(flags, count):
    if not 1 <= count <= 15:
        raise ValueError("Use 1-15 flags per uint16 field (65535 reserved for NoData)")
    return np.stack([((flags >> i) & 1).astype(bool) for i in range(count)])


def sar_phase(folder, pilot, grid, inside):
    metadata = json.loads((pilot / "metadata.json").read_text(encoding="utf-8"))
    detections, details, _refs, _events = sar_images(metadata, grid)
    if len(detections) > 15:
        raise ValueError("Too many SAR dates for this diagnostic bit field")
    positives = ee.Image.constant(0).toUint16()
    supported = ee.Image.constant(0).toUint16()
    for index, image in enumerate(detections):
        positives = positives.bitwiseOr(
            image.unmask(0, False).toUint16().multiply(2**index).toUint16()
        )
        supported = supported.bitwiseOr(
            image.mask().unmask(0, False).gt(0).toUint16().multiply(2**index).toUint16()
        )
    export_image(
        positives.rename("positive_bits").addBands(supported.rename("support_bits")),
        folder / "sar_bits.tif",
        grid,
        inside,
        dtype="uint16",
        nodata=65535,
    )
    save_json(
        folder / "sar_scenes.json",
        {
            "scenes": details,
            "source_units": "dB",
            "formula": "reference_dB - event_dB >= 3 AND event_dB <= -18",
            "power_ratio_equivalent": float(10 ** (3 / 10)),
            "event_power_ceiling": float(10 ** (-18 / 10)),
            "aggregation": "OR across all compatible dates and tracks; no repeat-water requirement",
        },
    )


def optical_phase(folder, region, grid, inside):
    windows = {
        "summer": ("2023-08-01", "2023-10-15"),
        "march": ("2024-03-01", "2024-03-25"),
        "event": ("2024-04-10", "2024-05-20"),
        "old_event": ("2024-04-01", "2024-05-01"),
    }
    observations = {}
    for name, window in windows.items():
        valid, water, dry, meta = observation_stats(region, (window,), grid.crs.to_string())
        if meta["observation_days"] >= 255:
            raise ValueError("Too many days for uint8 diagnostic counters")
        collection = (
            ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(region)
            .filterDate(*window)
        )
        meta.update(
            ee.Dictionary(
                {
                    "scene_ids": collection.aggregate_array("system:index"),
                    "times_ms": collection.aggregate_array("system:time_start"),
                }
            ).getInfo()
        )
        observations[name] = meta
        export_image(
            ee.Image.cat(valid.rename("valid"), water.rename("water"), dry.rename("dry")).toByte(),
            folder / f"optical_counts_{name}.tif",
            grid,
            inside,
        )
        save_json(folder / f"optical_observations_{name}.json", meta)
    variants = {
        "summer_new_event": ("summer", "event"),
        "march_new_event": ("march", "event"),
        "summer_old_event": ("summer", "old_event"),
    }
    masks = []
    for name, (ref, event) in variants.items():
        print("Building optical diagnostic", name, flush=True)
        mask, _references, _event_meta = build_optical_mask(
            "atyrau",
            region,
            grid.crs.to_string(),
            event_window=windows[event],
            reference_groups=((windows[ref],),),
        )
        masks.append(mask.rename(name))
    export_image(ee.Image.cat(masks).toByte(), folder / "optical_masks.tif", grid, inside)
    save_json(
        folder / "optical_policy.json",
        {
            "status": "diagnostic_optical_not_ground_truth_not_approved_inventory",
            "variants": {
                name: {"reference": windows[ref], "event": windows[event]}
                for name, (ref, event) in variants.items()
            },
            "end_dates": "exclusive",
            "reference_policy": "valid days >=2 AND water days ==0 AND dry/valid >=0.8",
            "water_policy": "SCL 4/5/6, MNDWI >=0.15 AND NDVI <=0.25",
            "flood_policy": (
                "water days >=2 AND connected component >=8 pixels AND eligible dry reference"
            ),
            "non_flood_policy": (
                "valid days >=3 AND water days==0 AND all valid days dry AND eligible dry reference"
            ),
            "permanent_policy": "JRC seasonality ==12 OR occurrence >=90",
            "seasonality_limit": (
                "summer/autumn versus spring changes vegetation, soils and "
                "temporary water; strict reference can exclude genuine recurrent floodplain water"
            ),
            "observation_metadata": observations,
        },
    )


def context_phase(folder, region, grid, inside):
    water = ee.Image("JRC/GSW1_4/GlobalSurfaceWater")
    cover = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    export_image(
        ee.Image.cat(
            cover.rename("worldcover_2021"),
            water.select("seasonality").unmask(0),
            water.select("occurrence").unmask(0),
        ).toByte(),
        folder / "context.tif",
        grid,
        inside,
    )
    rivers = ee.FeatureCollection("WWF/HydroSHEDS/v1/FreeFlowingRivers").filterBounds(region)

    def clipped(feature):
        return ee.Feature(
            feature.geometry().intersection(region, 30),
            {"GOID": feature.get("GOID"), "RIV_ORD": feature.get("RIV_ORD")},
        )

    save_json(folder / "rivers.geojson", rivers.map(clipped).getInfo())
    for name, window in (
        ("reference", ("2023-08-01", "2023-10-15")),
        ("event", ("2024-04-10", "2024-05-20")),
    ):

        def clear(image):
            scl = image.select("SCL")
            return image.select(["B4", "B3", "B2"]).updateMask(
                scl.eq(4).Or(scl.eq(5)).Or(scl.eq(6))
            )

        collection = (
            ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(region)
            .filterDate(*window)
        )
        rgb = (
            collection.map(clear)
            .median()
            .visualize(bands=["B4", "B3", "B2"], min=0, max=3000)
            .unmask(0, False)
            .toByte()
        )
        export_image(rgb, folder / f"rgb_{name}.tif", grid, inside, nodata=None)
    save_json(
        folder / "context_sources.json",
        {
            "landcover": (
                "ESA/WorldCover/v200 (2021), nearest 30 m diagnostic context "
                "only, not a TG-18/19 factor output"
            ),
            "water": "JRC/GSW1_4/GlobalSurfaceWater historical water, not 2024 flood truth",
            "rivers": (
                "WWF/HydroSHEDS/v1/FreeFlowingRivers; approx 500 m source, "
                "approximate river context only"
            ),
            "rgb": (
                "Sentinel-2 clear-pixel median composites, not a single "
                "acquisition; 0..3000 display stretch"
            ),
            "no_independent_ground_truth": True,
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["initialize", "sar", "optical", "context"])
    parser.add_argument("--project", default="extended-inn-423320-f9")
    parser.add_argument("--pilot-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    settings = load_settings()
    grid = city_grid(settings, "atyrau")
    if grid.resolution != 30:
        raise ValueError("This diagnostic experiment is defined on the approved 30 m grid")
    frame, _polygon, inside = analysis_domain(settings, "atyrau", grid)
    if args.phase == "initialize":
        args.output_dir.mkdir(parents=True, exist_ok=False)
        save_json(
            args.output_dir / "preserved_pilot_hashes.json",
            {
                p.name: file_hashes(p)
                for p in sorted(args.pilot_dir.parent.glob("atyrau-s1-*-pilot0[12]"))
            },
        )
        save_json(
            args.output_dir / "experiment.json",
            {
                "city": "atyrau",
                "pilot": str(args.pilot_dir.resolve()),
                "thresholds_changed": False,
                "grid": {
                    "crs": grid.crs.to_string(),
                    "transform": list(grid.transform)[:6],
                    "width": grid.width,
                    "height": grid.height,
                },
                "status": "diagnostic_only_not_scientific_acceptance",
            },
        )
        return
    ee.Initialize(project=args.project)
    region = ee.Geometry(mapping(frame.geometry.iloc[0]), proj="EPSG:4326", geodesic=False)
    {
        "sar": lambda: sar_phase(args.output_dir, args.pilot_dir, grid, inside),
        "optical": lambda: optical_phase(args.output_dir, region, grid, inside),
        "context": lambda: context_phase(args.output_dir, region, grid, inside),
    }[args.phase]()


if __name__ == "__main__":
    main()
