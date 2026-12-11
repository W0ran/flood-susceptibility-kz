"""TG-20 adapter: common Settings/AOI/Grid, original detectors, versioned output."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import ee
import numpy as np
import rasterio
import yaml
from rasterio.features import geometry_mask
from rasterio.transform import rowcol
from rasterio.warp import transform
from shapely.geometry import Point, mapping

from pipeline.align import city_grid
from pipeline.aoi import city_aoi
from pipeline.config import Settings
from pipeline.flood_inventory import (
    NODATA,
    build_flood_mask,
    download_mask,
    generate_points,
    select_spaced_pixels,
)
from pipeline.paths import PROJECT_ROOT

INTEGRATION_COMMIT = "6b41bece5b47f07dcece997d53dfd062a0eee406"


@dataclass(frozen=True)
class InventoryOptions:
    method: str = "s1"
    target_per_class: int = 200
    minimum_distance_m: float = 120
    block_size_m: float = 1000
    seed: int = 42
    change_threshold_db: float = 3
    water_threshold_db: float = -18
    allowed_tracks: tuple[tuple[str, int], ...] | None = None
    optical_reference_groups: tuple | None = None

    def __post_init__(self):
        if self.method not in ("s1", "s2"):
            raise ValueError("method must be s1 or s2")
        if (
            isinstance(self.target_per_class, bool)
            or not isinstance(self.target_per_class, int)
            or self.target_per_class < 1
        ):
            raise ValueError("target_per_class must be a positive integer")
        for value in (self.minimum_distance_m, self.block_size_m):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Distance and block size must be finite and positive")
        for value in (self.change_threshold_db, self.water_threshold_db):
            if not math.isfinite(value):
                raise ValueError("Thresholds must be finite")
        if self.allowed_tracks is not None:
            if not self.allowed_tracks or any(
                p not in ("ASCENDING", "DESCENDING") or not 1 <= o <= 175
                for p, o in self.allowed_tracks
            ):
                raise ValueError("Invalid Sentinel-1 orbit selection")
        if self.method == "s2" and not self.optical_reference_groups:
            raise ValueError("Sentinel-2 requires an explicitly approved optical reference policy")
        if self.optical_reference_groups:
            for group in self.optical_reference_groups:
                if not group:
                    raise ValueError("Empty optical reference group")
                for start, end in group:
                    if date.fromisoformat(start) >= date.fromisoformat(end):
                        raise ValueError("Invalid optical reference interval")


def load_options(city_id: str, path: Path | None = None) -> InventoryOptions:
    with (path or PROJECT_ROOT / "config" / "inventory.yaml").open(encoding="utf-8") as stream:
        raw = yaml.safe_load(stream)
    options = dict(raw["defaults"])
    options.update(raw.get("cities", {}).get(city_id, {}))
    if options.get("allowed_tracks") is not None:
        options["allowed_tracks"] = tuple(tuple(track) for track in options["allowed_tracks"])
    return InventoryOptions(**options)


def analysis_domain(settings: Settings, city_id: str, grid):
    frame = city_aoi(settings, city_id)
    analysis = frame[frame.kind == "analysis"].copy()
    polygon = analysis.to_crs(grid.crs).geometry.iloc[0]
    inside = geometry_mask(
        [mapping(polygon)],
        out_shape=(grid.height, grid.width),
        transform=grid.transform,
        invert=True,
        all_touched=False,
    )
    return analysis, polygon, inside


def write_raster(path: Path, data: np.ndarray, grid) -> None:
    """Exclusive creation: serialize GTiff in memory before opening a new destination."""
    from rasterio.io import MemoryFile

    with MemoryFile() as memory:
        with memory.open(**grid.profile(dtype="uint8", nodata=NODATA)) as dst:
            dst.write(data.astype(np.uint8), 1)
        payload = memory.read()
    with path.open("xb") as stream:
        stream.write(payload)


def validate_points(mask_path: Path, points_path: Path, polygon, options: InventoryOptions) -> dict:
    with points_path.open(encoding="utf-8", newline="") as stream:
        points = list(csv.DictReader(stream))
    with rasterio.open(mask_path) as src:
        data = src.read(1)
        longitudes = [float(p["longitude"]) for p in points]
        latitudes = [float(p["latitude"]) for p in points]
        xs, ys = transform("EPSG:4326", src.crs, longitudes, latitudes) if points else ([], [])
        rows, cols = rowcol(src.transform, xs, ys) if points else ([], [])
        centers = []
        for p, x, y, row, col in zip(points, xs, ys, rows, cols, strict=True):
            if not polygon.covers(Point(x, y)):
                raise ValueError("Sample outside analysis AOI")
            if not (0 <= row < src.height and 0 <= col < src.width) or int(data[row, col]) != int(
                p["label"]
            ):
                raise ValueError("Sample label differs from raster")
            bx = math.floor(x / options.block_size_m)
            by = math.floor(y / options.block_size_m)
            block = f"{p['city']}_{bx}_{by}"
            if p["block_id"] != block:
                raise ValueError("Incorrect spatial block")
            centers.append(src.xy(row, col))
        # CSV coordinates are rounded to 8 decimals; distance is defined at cell centers.
        distance = None
        if len(centers) > 1:
            xy = np.asarray(centers)
            distances = np.linalg.norm(xy[:, None, :] - xy[None, :, :], axis=2)
            np.fill_diagonal(distances, np.inf)
            distance = float(distances.min())
            if distance < options.minimum_distance_m - 1e-8:
                raise ValueError("Minimum sample distance violated")
        expected = select_spaced_pixels(
            data,
            options.target_per_class,
            options.seed,
            min_distance=options.minimum_distance_m,
            resolution=src.res[0],
        )
        actual = {
            label: [
                (int(r), int(c))
                for p, r, c in zip(points, rows, cols, strict=True)
                if int(p["label"]) == label
            ]
            for label in (0, 1)
        }
        if actual != expected:
            raise ValueError("Sampling is not reproducible")
    return {
        "points": len(points),
        "blocks": len({p["block_id"] for p in points}),
        "minimum_distance_m": distance,
        "inside_analysis_aoi": True,
        "labels_match_raster": True,
        "reproducible": True,
    }


def summarize(
    data: np.ndarray,
    inside: np.ndarray,
    permanent: np.ndarray | None,
    observed: np.ndarray | None,
    resolution: float,
) -> dict:
    def count(a):
        return int(np.count_nonzero(a))

    total = count(inside)
    valid = inside & ((data == 0) | (data == 1))
    stats = {
        "analysis_pixels": total,
        "outside_analysis_pixels": count(~inside),
        "valid_pixels": count(valid),
        "unknown_pixels": count(inside & (data == NODATA)),
        "flood_pixels": count(inside & (data == 1)),
        "non_flood_pixels": count(inside & (data == 0)),
        "valid_fraction": count(valid) / total if total else None,
    }
    stats["flood_area_km2"] = stats["flood_pixels"] * resolution**2 / 1e6
    stats["analysis_raster_area_km2"] = total * resolution**2 / 1e6
    if permanent is not None and observed is not None:
        water = inside & (permanent == 1)
        support = inside & (observed == 1)
        stats.update(
            permanent_water_pixels=count(water),
            permanent_water_area_km2=count(water) * resolution**2 / 1e6,
            observation_support_pixels=count(support),
            observation_support_fraction=count(support) / total if total else None,
            unknown_non_permanent_pixels=count(inside & (data == NODATA) & ~water),
            unknown_unobserved_non_permanent_pixels=count(
                inside & (data == NODATA) & ~water & ~support
            ),
            unknown_observed_non_permanent_pixels=count(
                inside & (data == NODATA) & ~water & support
            ),
        )
        if np.any(valid & water):
            raise ValueError("Permanent water was not excluded")
    return stats


def run(
    settings: Settings,
    city_id: str,
    *,
    project: str | None = None,
    run_id: str | None = None,
    options: InventoryOptions | None = None,
    options_path: Path | None = None,
    output_root: Path | None = None,
    force: bool = False,
    **_,
) -> Path:
    """Produce a pilot inventory; every run gets a new directory, never overwritten."""
    city = settings.city(city_id)
    if force:
        raise ValueError("Inventory refuses --force; choose a new run id")
    if not project:
        raise ValueError("Earth Engine --project is required; existing authorization is reused")
    if not run_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", run_id):
        raise ValueError("An explicit safe --run-id is required")
    options = options or load_options(city.id, options_path)
    grid = city_grid(settings, city.id)
    analysis, polygon, inside = analysis_domain(settings, city.id, grid)
    if not np.any(inside):
        raise ValueError("Empty analysis AOI on grid")
    folder = (output_root or PROJECT_ROOT / "data" / "processed") / city.id / "inventory" / run_id
    # Atomic directory creation reserves the whole run against concurrent writers.
    # No code path opens a file in a pre-existing result directory.
    folder.mkdir(parents=True, exist_ok=False)
    try:
        print(f"TG-20 pilot {city.id}: {folder}", flush=True)
        ee.Initialize(project=project)
        region = ee.Geometry(mapping(analysis.geometry.iloc[0]), proj="EPSG:4326", geodesic=False)
        reference = tuple(d.isoformat() for d in settings.reference_window)
        event = tuple(d.isoformat() for d in city.flood_window)
        if options.method == "s1":
            image, tracks = build_flood_mask(
                region,
                grid.crs.to_string(),
                reference_window=reference,
                event_window=event,
                resolution=grid.resolution,
                crs_transform=list(grid.transform)[:6],
                change_threshold=options.change_threshold_db,
                water_threshold=options.water_threshold_db,
                allowed_tracks=options.allowed_tracks,
                diagnostics=True,
                clip_to_region=False,
            )
            scene_metadata = {"tracks": tracks}
        else:
            from pipeline.flood_optical import build_optical_mask

            image, refs, during = build_optical_mask(
                city.id,
                region,
                grid.crs.to_string(),
                event_window=event,
                reference_groups=options.optical_reference_groups,
            )
            scene_metadata = {"reference_observations": refs, "event_observations": during}
        raw_path = folder / "observations.tif"
        download_mask(image, region, grid.crs.to_string(), raw_path, grid=grid)
        with rasterio.open(raw_path) as src:
            raw = src.read()
        data = raw[0].copy()
        data[~inside] = NODATA
        if not set(np.unique(data)) <= {0, 1, NODATA}:
            raise ValueError("Unexpected categorical values")
        mask_path = folder / "flood_mask.tif"
        write_raster(mask_path, data, grid)
        permanent, observed = (raw[1], raw[2]) if options.method == "s1" else (None, None)
        stats = summarize(data, inside, permanent, observed, grid.resolution)
        for name, values in (("permanent_water", permanent), ("observation_support", observed)):
            if values is not None:
                values = values.copy()
                values[~inside] = NODATA
                write_raster(folder / f"{name}.tif", values, grid)
        analysis.to_file(folder / "analysis_aoi.geojson", driver="GeoJSON")
        points_path = folder / "training_points.csv"
        counts = generate_points(
            mask_path,
            points_path,
            city.id,
            target=options.target_per_class,
            seed=options.seed,
            min_distance=options.minimum_distance_m,
            resolution=grid.resolution,
            block_size=options.block_size_m,
        )
        validation = validate_points(mask_path, points_path, polygon, options)
        metadata = {
            "status": "real_pilot_not_final_accepted_inventory",
            "city": city.id,
            "created_utc": datetime.now(UTC).isoformat(),
            "earth_engine_project": project,
            "method": options.method,
            "options": asdict(options),
            "reference_window": reference,
            "event_window": event,
            "interval_end": "exclusive",
            "analysis_mask_policy": (
                "local pixel-center rasterization on common grid; SAR not clipped in EE"
            ),
            "input_configuration_sha256": {
                "cities.yaml": hashlib.sha256(
                    (PROJECT_ROOT / "config/cities.yaml").read_bytes()
                ).hexdigest(),
                "inventory_options": hashlib.sha256(
                    json.dumps(asdict(options), sort_keys=True).encode()
                ).hexdigest(),
            },
            "config_snapshot": {
                "urban_bbox": city.urban_bbox,
                "analysis_buffer_km": settings.analysis_buffer(city),
                "processing_buffer_km": settings.processing_buffer_km,
            },
            "pipeline_stack_commit": INTEGRATION_COMMIT,
            "tg20_base_commit": "24c37ee1d802cd5c2599f336d4d1faa82e1caf56",
            "grid": {
                "crs": grid.crs.to_string(),
                "transform": list(grid.transform)[:6],
                "width": grid.width,
                "height": grid.height,
                "resolution_m": grid.resolution,
                "dtype": "uint8",
                "nodata": NODATA,
                "resampling": "nearest",
            },
            "statistics": stats,
            "point_counts": counts,
            "sampling_validation": validation,
            "sample_target_met": all(n == options.target_per_class for n in counts.values()),
            "permanent_water_policy": "JRC/GSW1_4/GlobalSurfaceWater seasonality == 12"
            if options.method == "s1"
            else "JRC seasonality == 12 OR occurrence >= 90",
            "external_validation": "pending_independent_georeferenced_reference_and_QGIS_review",
            **scene_metadata,
        }
        metadata["sha256"] = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.iterdir())
            if p.is_file()
        }
        with (folder / "metadata.json").open("x", encoding="utf-8") as stream:
            json.dump(metadata, stream, indent=2, ensure_ascii=False)
        print(json.dumps(metadata, indent=2, ensure_ascii=False), flush=True)
        return folder
    except Exception as exc:
        # Preserve any downloaded diagnostics, label the incomplete run; retry with a new id.
        with (folder / "failure.json").open("x", encoding="utf-8") as stream:
            json.dump(
                {
                    "status": "incomplete",
                    "error_type": type(exc).__name__,
                    "message": str(exc).split("https://")[0],
                },
                stream,
                indent=2,
            )
        raise
