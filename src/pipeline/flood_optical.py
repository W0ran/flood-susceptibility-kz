import argparse
import json

import ee
import numpy as np
import rasterio

from .download_dem import get_city_bbox
from .flood_inventory import (
    NODATA,
    POINTS_PER_CLASS,
    PROJECT_ROOT,
    SCALE,
    download_mask,
    generate_points,
    get_crs,
)

OUTPUT_DIR = PROJECT_ROOT / "data" / "processed" / "flood_inventory_optical"

MNDWI_THRESHOLD = 0.15
NDVI_THRESHOLD = 0.25
MIN_WATER_DAYS = 2
MIN_DRY_DAYS = 3
MIN_COMPONENT_SIZE = 8

FLOOD_PERIOD = ("2024-04-01", "2024-05-01")

HISTORICAL_PERIODS = (
    ("2022-04-01", "2022-05-01"),
    ("2023-04-01", "2023-05-01"),
)

SUMMER_PERIOD = ("2023-06-01", "2023-09-01")
MARCH_PERIOD = ("2024-03-01", "2024-03-25")


def classify_image(image):
    scl = image.select("SCL")

    valid = scl.eq(4).Or(scl.eq(5)).Or(scl.eq(6))

    mndwi = image.normalizedDifference(["B3", "B11"])
    ndvi = image.normalizedDifference(["B8", "B4"])

    water = mndwi.gte(MNDWI_THRESHOLD).And(ndvi.lte(NDVI_THRESHOLD)).rename("water")

    dry = mndwi.lte(0).And(scl.eq(4).Or(scl.eq(5))).rename("dry")

    return (
        water.addBands(dry).updateMask(valid).toByte().copyProperties(image, ["system:time_start"])
    )


def get_collection(region, periods):
    source = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(region)

    collection = ee.ImageCollection([])

    for start, end in periods:
        collection = collection.merge(source.filterDate(start, end))

    return collection


def daily_collection(collection, crs):
    def add_date(image):
        return image.set(
            "observation_date",
            image.date().format("YYYY-MM-dd"),
        )

    classified = collection.map(classify_image).map(add_date)

    dates = classified.aggregate_array("observation_date").distinct().sort()

    def mosaic_day(date):
        date = ee.String(date)

        return (
            classified.filter(ee.Filter.eq("observation_date", date))
            .mosaic()
            .reproject(crs=crs, scale=SCALE)
            .set("observation_date", date)
        )

    return ee.ImageCollection.fromImages(dates.map(mosaic_day))


def observation_stats(region, periods, crs):
    collection = get_collection(region, periods)

    image_count = collection.size().getInfo()

    if image_count == 0:
        raise RuntimeError(f"No Sentinel-2 images: {periods}")

    daily = daily_collection(collection, crs)

    day_count = daily.size().getInfo()

    valid = daily.select("water").count().unmask(0)
    water = daily.select("water").sum().unmask(0)
    dry = daily.select("dry").sum().unmask(0)

    metadata = {
        "periods": [list(period) for period in periods],
        "images": image_count,
        "observation_days": day_count,
    }

    return valid, water, dry, metadata


def reference_dry(region, periods, crs):
    valid, water, dry, metadata = observation_stats(region, periods, crs)

    dry_reference = valid.gte(2).And(water.eq(0)).And(dry.divide(valid.max(1)).gte(0.8))

    return dry_reference, metadata


def build_optical_mask(city, region, crs, *, event_window=FLOOD_PERIOD, reference_groups=None):
    valid, water, dry, during_meta = observation_stats(region, (event_window,), crs)

    if reference_groups is not None:
        if not reference_groups:
            raise ValueError("An explicit optical reference policy is required")
        references = []
        baseline = ee.Image.constant(1)
        for periods in reference_groups:
            group_baseline, group_meta = reference_dry(region, periods, crs)
            baseline = baseline.And(group_baseline)
            references.append(group_meta)
    elif city == "atyrau":
        baseline, before_meta = reference_dry(region, (MARCH_PERIOD,), crs)

        references = [before_meta]
    else:
        spring, spring_meta = reference_dry(region, HISTORICAL_PERIODS, crs)

        summer, summer_meta = reference_dry(region, (SUMMER_PERIOD,), crs)

        baseline = spring.And(summer)
        references = [spring_meta, summer_meta]

    surface_water = ee.Image("JRC/GSW1_4/GlobalSurfaceWater")

    permanent = (
        surface_water.select("seasonality")
        .unmask(0)
        .eq(12)
        .Or(surface_water.select("occurrence").unmask(0).gte(90))
    )

    eligible = baseline.And(permanent.Not())

    candidates = (
        water.gte(MIN_WATER_DAYS)
        .And(eligible)
        .clip(region)
        .selfMask()
        .reproject(crs=crs, scale=SCALE)
    )

    positive = candidates.connectedPixelCount(100, True).gte(MIN_COMPONENT_SIZE).unmask(0)

    negative = valid.gte(MIN_DRY_DAYS).And(water.eq(0)).And(dry.eq(valid)).And(eligible).unmask(0)

    result = (
        positive.updateMask(positive.Or(negative))
        .rename("flood")
        .clip(region)
        .unmask(NODATA, False)
        .toByte()
    )

    return result, references, during_meta


def process_city(city):
    bbox = get_city_bbox(city)
    crs = get_crs(bbox)

    region = ee.Geometry.Rectangle(list(bbox), proj="EPSG:4326", geodesic=False)

    folder = OUTPUT_DIR / city
    folder.mkdir(parents=True, exist_ok=True)

    mask_path = folder / "flood_mask.tif"
    points_path = folder / "training_points.csv"
    metadata_path = folder / "metadata.json"

    print(f"Processing optical inventory: {city}", flush=True)

    image, references, during = build_optical_mask(city, region, crs)

    download_mask(image, region, crs, mask_path)

    counts = generate_points(mask_path, points_path, city)

    with rasterio.open(mask_path) as source:
        data = source.read(1)

    flooded = int(np.count_nonzero(data == 1))
    dry = int(np.count_nonzero(data == 0))
    unknown = int(np.count_nonzero(data == NODATA))

    metadata = {
        "city": city,
        "method": "Sentinel-2 MNDWI",
        "bbox": list(bbox),
        "crs": crs,
        "resolution_m": SCALE,
        "mndwi_threshold": MNDWI_THRESHOLD,
        "ndvi_threshold": NDVI_THRESHOLD,
        "minimum_water_days": MIN_WATER_DAYS,
        "minimum_dry_days": MIN_DRY_DAYS,
        "minimum_component_pixels": MIN_COMPONENT_SIZE,
        "reference_periods": references,
        "flood_period": during,
        "flooded_pixels": flooded,
        "dry_pixels": dry,
        "unknown_pixels": unknown,
        "candidate_flooded_area_km2": round(flooded * SCALE**2 / 1e6, 4),
        "point_counts": counts,
        "sample_target_met": all(count >= POINTS_PER_CLASS for count in counts.values()),
        "external_validation": "pending",
    }

    metadata_path.write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )

    print(json.dumps(metadata, indent=2))


def main():
    """Compatibility command; optical production always requires an explicit policy."""
    from pathlib import Path

    from .config import load_settings
    from .inventory import load_options, run

    parser = argparse.ArgumentParser(description="TG-20 optical diagnostic/inventory adapter")
    parser.add_argument("--city", required=True, help="canonical city ID or alias")
    parser.add_argument("--project", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--inventory-config",
        required=True,
        type=Path,
        help="explicit method=s2 and reference policy",
    )
    args = parser.parse_args()
    settings = load_settings()
    city = settings.city(args.city)
    options = load_options(city.id, args.inventory_config)
    if options.method != "s2":
        parser.error("optical command requires method=s2 in --inventory-config")
    run(settings, city.id, project=args.project, run_id=args.run_id, options=options)


if __name__ == "__main__":
    main()
