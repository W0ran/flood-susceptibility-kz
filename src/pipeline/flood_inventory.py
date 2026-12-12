import argparse
import csv
import heapq
import json
from pathlib import Path
from urllib.request import urlopen

import ee
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.warp import transform

from .config import load_settings
from .download_dem import get_city_bbox

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = PROJECT_ROOT / "data" / "processed" / "flood_inventory"

CITIES = tuple(load_settings().cities)

BEFORE_START = "2024-03-01"
BEFORE_END = "2024-03-25"
FLOOD_START = "2024-04-01"
FLOOD_END = "2024-05-01"

SCALE = 30
CHANGE_THRESHOLD = 3.0
WATER_THRESHOLD = -18.0
POINTS_PER_CLASS = 200
MIN_DISTANCE = 120
SEED = 42
NODATA = 255


def get_crs(bbox):
    longitude = (bbox[0] + bbox[2]) / 2
    zone = int((longitude + 180) // 6) + 1
    return f"EPSG:{32600 + zone}"


def get_collection(region):
    return (
        ee.ImageCollection("COPERNICUS/S1_GRD")
        .filterBounds(region)
        .filter(ee.Filter.eq("instrumentMode", "IW"))
        .filter(ee.Filter.eq("resolution_meters", 10))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
        .select("VH")
    )


def smooth_image(image, crs, *, resolution=SCALE, crs_transform=None):
    projection = {"crs": crs}
    if crs_transform is None:
        projection["scale"] = resolution
    else:
        projection["crsTransform"] = crs_transform
    image = image.reproject(**projection)
    return image.focalMedian(radius=1, units="pixels").updateMask(image.mask())


def make_detector(reference, change_threshold=CHANGE_THRESHOLD, water_threshold=WATER_THRESHOLD):
    def detect(image):
        change = reference.subtract(image)

        return change.gte(change_threshold).And(image.lte(water_threshold)).rename("flood").toByte()

    return detect


def build_flood_mask(
    region,
    crs,
    *,
    reference_window=(BEFORE_START, BEFORE_END),
    event_window=(FLOOD_START, FLOOD_END),
    resolution=SCALE,
    crs_transform=None,
    change_threshold=CHANGE_THRESHOLD,
    water_threshold=WATER_THRESHOLD,
    allowed_tracks=None,
    diagnostics=False,
    clip_to_region=True,
):
    collection = get_collection(region)

    before = collection.filterDate(*reference_window)
    during = collection.filterDate(*event_window)

    detections = []
    tracks = []

    for direction in ("ASCENDING", "DESCENDING"):
        direction_filter = ee.Filter.eq("orbitProperties_pass", direction)

        before_pass = before.filter(direction_filter)
        during_pass = during.filter(direction_filter)

        orbits = during_pass.aggregate_array("relativeOrbitNumber_start").distinct().getInfo()

        for orbit in sorted(orbits):
            if allowed_tracks is not None and (direction, orbit) not in allowed_tracks:
                continue
            orbit_filter = ee.Filter.eq("relativeOrbitNumber_start", orbit)

            pre = before_pass.filter(orbit_filter)
            post = during_pass.filter(orbit_filter)

            pre_count = pre.size().getInfo()
            post_count = post.size().getInfo()

            if pre_count < 2 or post_count == 0:
                continue

            scene_metadata = ee.Dictionary(
                {
                    "reference_scene_ids": pre.aggregate_array("system:index"),
                    "event_scene_ids": post.aggregate_array("system:index"),
                    "reference_times_ms": pre.aggregate_array("system:time_start"),
                    "event_times_ms": post.aggregate_array("system:time_start"),
                }
            ).getInfo()

            def smooth(image):
                return smooth_image(image, crs, resolution=resolution, crs_transform=crs_transform)

            pre = pre.map(smooth)
            post = post.map(smooth)

            reference = pre.median().updateMask(pre.count().gte(2))

            detections.append(
                post.map(make_detector(reference, change_threshold, water_threshold)).max()
            )

            tracks.append(
                {
                    "direction": direction,
                    "orbit": orbit,
                    "before_images": pre_count,
                    "flood_images": post_count,
                    **scene_metadata,
                }
            )

    if not detections:
        raise RuntimeError("No comparable Sentinel-1 scenes found")

    flood = ee.ImageCollection.fromImages(detections).max()

    observed = flood.mask().unmask(0).gt(0).rename("observed")

    permanent_water = (
        ee.Image("JRC/GSW1_4/GlobalSurfaceWater").select("seasonality").unmask(0).eq(12)
    )

    flood = flood.updateMask(permanent_water.Not()).rename("flood")
    if clip_to_region:
        flood = flood.clip(region)
    flood = flood.unmask(NODATA, False).toByte()

    if diagnostics:
        flood = flood.addBands(permanent_water.rename("permanent").toByte())
        flood = flood.addBands(observed.toByte())
    return flood, tracks


def download_mask(image, region, crs, path, *, grid=None):
    """Download categorical bands, optionally on the exact common grid; never overwrite."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    params = {"region": region, "crs": crs, "format": "GEO_TIFF"}
    if grid is None:
        params["scale"] = SCALE
    else:
        params["crs_transform"] = list(grid.transform)[:6]
        params["dimensions"] = [grid.width, grid.height]
        # With a complete grid EE ignores region. Clipping is done by the caller.
        params.pop("region")
    url = image.getDownloadURL(params)
    with urlopen(url, timeout=300) as response:
        content = response.read()
    with MemoryFile(content) as memory, memory.open() as source:
        data = source.read()
        profile = source.profile.copy()
        if grid is not None and (
            source.crs != grid.crs
            or source.transform != grid.transform
            or source.width != grid.width
            or source.height != grid.height
        ):
            raise ValueError("Earth Engine returned a different raster grid")
    profile.update(driver="GTiff", dtype="uint8", nodata=NODATA, compress="deflate")
    with MemoryFile() as memory:
        with memory.open(**profile) as destination:
            destination.write(data.astype(np.uint8))
        payload = memory.read()
    # Exclusive create is the no-clobber operation, including concurrent writers.
    with path.open("xb") as destination:
        destination.write(payload)


def sparse_first_indices(data, rng, target, *, min_distance=MIN_DISTANCE, resolution=SCALE):
    height, width = data.shape
    radius = int(np.ceil(min_distance / resolution))

    offsets = [
        (dy, dx)
        for dy in range(-radius, radius + 1)
        for dx in range(-radius, radius + 1)
        if 0 < (dy * resolution) ** 2 + (dx * resolution) ** 2 < min_distance**2
    ]

    active = {tuple(map(int, point)) for point in np.argwhere(data == 1)}

    graph = {}

    for row, col in sorted(active):
        graph[(row, col)] = {
            (row + dy, col + dx) for dy, dx in offsets if (row + dy, col + dx) in active
        }

    heap = [(len(neighbors), rng.random(), point) for point, neighbors in graph.items()]

    heapq.heapify(heap)

    selected = []

    while heap and len(selected) < target:
        degree, _, point = heapq.heappop(heap)

        if point not in graph:
            continue

        if degree != len(graph[point]):
            continue

        row, col = point

        if 0 <= row < height and 0 <= col < width:
            selected.append(row * width + col)

        excluded = graph[point] | {point}

        for removed in sorted(excluded):
            neighbors = graph.pop(removed, set())

            for neighbor in sorted(neighbors):
                if neighbor in graph:
                    graph[neighbor].discard(removed)

                    heapq.heappush(
                        heap,
                        (
                            len(graph[neighbor]),
                            rng.random(),
                            neighbor,
                        ),
                    )

    return selected


def select_spaced_pixels(
    data,
    target=POINTS_PER_CLASS,
    seed=SEED,
    *,
    min_distance=MIN_DISTANCE,
    resolution=SCALE,
):
    if target < 1 or not np.isfinite(min_distance) or min_distance <= 0:
        raise ValueError("Positive target and finite positive distance required")
    if not np.isfinite(resolution) or resolution <= 0:
        raise ValueError("Finite positive resolution required")
    rng = np.random.default_rng(seed)

    radius = int(np.ceil(min_distance / resolution))

    offsets = np.arange(-radius, radius + 1)

    dy, dx = np.meshgrid(offsets, offsets, indexing="ij")

    disk = (dx * resolution) ** 2 + (dy * resolution) ** 2 < min_distance**2

    candidates = {label: np.flatnonzero(data.ravel() == label) for label in (0, 1)}

    best = {0: [], 1: []}

    height, width = data.shape

    for attempt in range(9):
        blocked = np.zeros(data.shape, dtype=bool)

        selected = {0: [], 1: []}

        for label in (1, 0):
            if label == 1 and attempt == 8:
                order = sparse_first_indices(
                    data, rng, target, min_distance=min_distance, resolution=resolution
                )
            else:
                order = rng.permutation(candidates[label])

            for index in order:
                row, col = divmod(int(index), width)

                if blocked[row, col]:
                    continue

                selected[label].append((row, col))

                r0 = max(0, row - radius)
                r1 = min(height, row + radius + 1)

                c0 = max(0, col - radius)
                c1 = min(width, col + radius + 1)

                dr = r0 - row + radius
                dc = c0 - col + radius

                blocked[r0:r1, c0:c1] |= disk[
                    dr : dr + r1 - r0,
                    dc : dc + c1 - c0,
                ]

                if len(selected[label]) >= target:
                    break

        count = min(
            len(selected[0]),
            len(selected[1]),
        )

        if count > len(best[0]):
            best = {label: selected[label][:count] for label in (0, 1)}

        if count >= target:
            break

    return best


def generate_points(
    mask_path,
    points_path,
    city,
    *,
    target=POINTS_PER_CLASS,
    seed=SEED,
    min_distance=MIN_DISTANCE,
    resolution=SCALE,
    block_size=1000,
):
    if not np.isfinite(block_size) or block_size <= 0:
        raise ValueError("Finite positive block size required")

    with rasterio.open(mask_path) as source:
        data = source.read(1)
        affine = source.transform
        crs = source.crs

    if (
        crs is None
        or not crs.is_projected
        or crs.linear_units.lower() not in ("metre", "meter")
        or not np.isclose(affine.a, resolution)
        or not np.isclose(affine.e, -resolution)
        or not np.isclose(affine.b, 0)
        or not np.isclose(affine.d, 0)
    ):
        raise ValueError("Expected a north-up metric grid at the configured resolution")

    selected = select_spaced_pixels(
        data, target, seed, min_distance=min_distance, resolution=resolution
    )

    counts = {"0": 0, "1": 0}

    with points_path.open("x", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)

        writer.writerow(
            [
                "city",
                "longitude",
                "latitude",
                "label",
                "block_id",
            ]
        )

        for label in (0, 1):
            points = selected[label]

            if not points:
                continue

            rows, cols = zip(*points, strict=True)

            xs, ys = rasterio.transform.xy(affine, rows, cols)

            longitude, latitude = transform(crs, "EPSG:4326", xs, ys)

            for lon, lat, x, y in zip(longitude, latitude, xs, ys, strict=True):
                block_x = int(np.floor(x / block_size))
                block_y = int(np.floor(y / block_size))

                block_id = f"{city}_{block_x}_{block_y}"

                writer.writerow(
                    [
                        city,
                        round(lon, 8),
                        round(lat, 8),
                        label,
                        block_id,
                    ]
                )

            counts[str(label)] = len(points)

    return counts


def process_city(city):
    bbox = get_city_bbox(city)
    crs = get_crs(bbox)

    region = ee.Geometry.Rectangle(list(bbox), proj="EPSG:4326", geodesic=False)

    folder = OUTPUT_DIR / city
    folder.mkdir(parents=True, exist_ok=True)

    mask_path = folder / "flood_mask.tif"
    points_path = folder / "training_points.csv"
    metadata_path = folder / "metadata.json"

    print(f"Processing {city}")

    image, tracks = build_flood_mask(region, crs)

    download_mask(image, region, crs, mask_path)

    counts = generate_points(mask_path, points_path, city)

    with rasterio.open(mask_path) as source:
        data = source.read(1)

        flooded_pixels = int(np.count_nonzero(data == 1))
        observed_pixels = int(np.count_nonzero((data == 0) | (data == 1)))

    metadata = {
        "city": city,
        "bbox": list(bbox),
        "crs": crs,
        "resolution_m": SCALE,
        "before_period": [BEFORE_START, BEFORE_END],
        "flood_period": [FLOOD_START, FLOOD_END],
        "change_threshold_db": CHANGE_THRESHOLD,
        "water_threshold_db": WATER_THRESHOLD,
        "minimum_point_distance_m": MIN_DISTANCE,
        "observed_pixels": observed_pixels,
        "flooded_pixels": flooded_pixels,
        "flooded_area_km2": flooded_pixels * SCALE**2 / 1e6,
        "point_counts": counts,
        "tracks": tracks,
        "sample_target_met": all(count >= POINTS_PER_CLASS for count in counts.values()),
        "external_validation": "pending",
    }

    metadata_path.write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )

    print(json.dumps(metadata, indent=2))


def main():
    """Compatibility command, delegated to the canonical common-grid inventory adapter."""
    from .inventory import run

    parser = argparse.ArgumentParser(description="TG-20 Sentinel-1 inventory (common pipeline)")
    parser.add_argument("--city", required=True, help="canonical city ID or alias")
    parser.add_argument("--project", required=True)
    parser.add_argument("--run-id", required=True, help="new output version; never overwritten")
    args = parser.parse_args()
    settings = load_settings()
    city = settings.city(args.city)
    run(settings, city.id, project=args.project, run_id=args.run_id)


if __name__ == "__main__":
    main()
