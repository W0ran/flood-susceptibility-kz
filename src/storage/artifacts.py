"""Validate immutable TG-22 snapshots without loading a fitted Python model."""

import csv
import json
import math
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from shapely.geometry import Polygon, mapping
from shapely.ops import transform
from src.model.random_forest import _verify_training_bundle, grid_sha256, record_sha256
from src.model.shap_explainability import aggregate_zones, sha256, validate_spatial
from src.model.susceptibility_maps import load_breaks, verify_maps
from src.storage.queries import require_kind

CITIES = {"petropavl", "oral", "kulsary", "atyrau"}


def read_json(path):
    def reject(value):
        raise ValueError(f"Non-finite JSON value: {value}")

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        return json.loads(
            Path(path).read_text(encoding="utf-8"),
            parse_constant=reject,
            object_pairs_hook=unique_pairs,
        )
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("Missing or corrupt JSON artifact") from error


def digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Expected SHA-256 identifier")
    return value


@contextmanager
def snapshot(bundle, *, opaque_model=False):
    source = Path(bundle).absolute()
    with TemporaryDirectory(prefix="tg24-validated-") as temporary:
        target = Path(temporary)
        if source.is_symlink() or not source.is_dir():
            raise ValueError("Supply a regular completed bundle directory")
        for entry in source.iterdir():
            if entry.is_symlink() or not entry.is_file():
                raise ValueError("Bundle links/subdirectories are forbidden")
            if entry.suffix.lower() in {".joblib", ".pkl", ".pickle"} and not (
                opaque_model and entry.name == "model.joblib"
            ):
                raise ValueError("Model deserialization artifacts are not storage inputs")
            shutil.copyfile(entry, target / entry.name)
            if entry.suffix == ".json":
                read_json(target / entry.name)
        yield target


def validate_training(directory, maps):
    metadata = read_json(directory / "metadata.json")
    _verify_training_bundle(directory, metadata)
    if metadata["artifact_kind"] != "rf_training" or metadata["format_version"] != 1:
        raise ValueError("Completed TG-22 RF training metadata required")
    if (
        metadata["model_sha256"] != maps["model_id"]
        or sha256(directory / "model.joblib") != maps["model_id"]
    ):
        raise ValueError("Training model hash differs from maps")
    if record_sha256(metadata["split"]) != maps["split_id"]:
        raise ValueError("Training frozen split differs from maps")
    if metadata["split_id"] != maps["split_id"]:
        raise ValueError("Training split_id mismatch")
    for key in ("feature_schema", "experiment", "positive_class"):
        if metadata[key] != maps[key]:
            raise ValueError(f"Training/maps identity mismatch: {key}")
    if not metadata["source_files"] or not metadata["versions"]:
        raise ValueError("Training input hashes and dependency versions required")
    for source in metadata["source_files"]:
        digest(source["sha256"])
    return metadata


def check_identity(metadata, expected):
    require_kind(metadata["experiment"]["data_kind"])
    notice = (
        "SYNTHETIC SOFTWARE TEST"
        if metadata["experiment"]["data_kind"] == "synthetic_test"
        else "real_inputs_as_declared"
    )
    if metadata["artifact_notice"] != notice:
        raise ValueError("Experiment/artifact notice mismatch")
    for key in ("city_id", "run_id", "grid_id"):
        if not isinstance(metadata[key], str) or not metadata[key].strip():
            raise ValueError("Missing city/grid/run identity")
    if metadata["city_id"] not in CITIES:
        raise ValueError("Unknown canonical city_id")
    for key in ("model_id", "split_id", "grid_sha256"):
        digest(metadata[key])
    if metadata["positive_class"] != 1 or metadata["output_space"] != "class_1_rf_score":
        raise ValueError("Unsupported score space; RF score is uncalibrated")
    if any(metadata[k] != expected[k] for k in ("city_id", "grid_id")):
        raise ValueError("Independent registry city/grid identity mismatch")
    grid = metadata["grid"]
    for key in ("crs", "transform", "shape"):
        if grid[key] != expected[key]:
            raise ValueError(f"Independent registry grid mismatch: {key}")
    if grid_sha256(grid["crs"], grid["transform"], grid["shape"]) != metadata["grid_sha256"]:
        raise ValueError("grid_sha256 mismatch")
    schema = metadata["feature_schema"]
    names = [f["name"] for f in schema]
    if not names or len(set(names)) != len(names) or any(not f.get("unit") for f in schema):
        raise ValueError("Feature schema must declare unique names and input units")


def footprint(grid):
    from affine import Affine

    crs = CRS.from_user_input(grid["crs"])
    if not crs.is_projected or any(axis.unit_name != "metre" for axis in crs.axis_info):
        raise ValueError("Projected metric raster CRS required for m2 areas")
    affine = Affine(*grid["transform"])
    height, width = grid["shape"]
    polygon = Polygon([affine * p for p in [(0, 0), (width, 0), (width, height), (0, height)]])
    wgs84 = transform(Transformer.from_crs(crs, 4326, always_xy=True).transform, polygon)
    if (
        wgs84.is_empty
        or not wgs84.is_valid
        or not all(math.isfinite(x) for x in wgs84.bounds)
        or not -180 <= wgs84.bounds[0] <= wgs84.bounds[2] <= 180
        or not -90 <= wgs84.bounds[1] <= wgs84.bounds[3] <= 90
    ):
        raise ValueError("Invalid WGS84 grid footprint")
    return mapping(wgs84)


def validate_maps(directory, expected):
    metadata = verify_maps(directory)["metadata"]
    check_identity(metadata, expected)
    classification = load_breaks(directory / "breaks.json")
    digest(metadata["classification_id"])
    domain = classification["fitting_domain"]
    if metadata["application_mode"] == "training_eligible_points" and any(
        domain[key] != metadata[key] for key in ("model_id", "split_id")
    ):
        raise ValueError("Classification fitting model/split mismatch")
    if metadata["fitting_domain"] != domain:
        raise ValueError("Classification provenance mismatch")
    if domain["model_id"] != metadata["model_id"] and not (
        metadata["config"]["allow_cross_model_fixed"] and metadata["config"]["approval_reference"]
    ):
        raise ValueError("Unapproved cross-model classification")
    if domain["model_id"] == metadata["model_id"] and domain["split_id"] != metadata["split_id"]:
        raise ValueError("Classification frozen split mismatch")
    legend = read_json(directory / "legend.json")
    with (directory / "class-statistics.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 5 or len(legend) != 5:
        raise ValueError("Five class statistics required")
    for row, reference in zip(rows, legend, strict=True):
        if set(row) != set(reference):
            raise ValueError("CSV statistics schema mismatch")
        for key, value in reference.items():
            if isinstance(value, bool):
                correct = row[key] == str(value)
            elif isinstance(value, (float, int)):
                correct = math.isclose(float(row[key]), value, rel_tol=1e-12, abs_tol=1e-12)
            else:
                correct = row[key] == str(value)
            if not correct:
                raise ValueError("CSV class statistics disagree with raster/legend")
    if metadata["units"] != {
        "rf_score.tif": "class_1_rf_score",
        "classes.tif": "susceptibility_class",
        "valid.tif": "eligibility",
    }:
        raise ValueError("Map metadata unit mismatch")
    return metadata, classification, legend, footprint(metadata["grid"])


def _compare_summary(saved, actual, tolerance):
    for key in ("city_id", "zone_id", "zone_kind", "model_id", "domain_cells", "valid_cells"):
        if saved[key] != actual[key]:
            raise ValueError(f"SHAP summary identity/count mismatch: {key}")
    for key in ("valid_area_m2", "mean_base_value", "mean_rf_score", "valid_coverage"):
        a, b = saved[key], actual[key]
        if (a is None) != (b is None) or (
            a is not None and not math.isclose(a, b, abs_tol=tolerance, rel_tol=1e-6)
        ):
            raise ValueError(f"SHAP summary statistic mismatch: {key}")
    if [f["feature_id"] for f in saved["features"]] != [
        f["feature_id"] for f in actual["features"]
    ]:
        raise ValueError("SHAP summary feature order mismatch")
    for original, computed in zip(saved["features"], actual["features"], strict=True):
        for key in ("signed_shap_contribution", "importance"):
            a, b = original[key], computed[key]
            if (a is None) != (b is None) or (
                a is not None and not math.isclose(a, b, abs_tol=tolerance, rel_tol=1e-6)
            ):
                raise ValueError("SHAP signed/absolute summary mismatch")


def validate_shap(directory, maps_directory, maps, expected):
    metadata = validate_spatial(directory)["metadata"]
    check_identity(metadata, expected)
    for key in ("model_id", "split_id", "feature_schema", "experiment", "grid_sha256"):
        if maps[key] != metadata[key]:
            raise ValueError(f"SHAP/maps identity mismatch: {key}")
    if maps["source_context"] != {k: metadata[k] for k in ("city_id", "run_id", "grid_id")}:
        raise ValueError("SHAP source_context mismatch")
    if maps["input_provenance"]["manifest_sha256"] != sha256(directory / "manifest.json"):
        raise ValueError("SHAP source manifest mismatch")
    with rasterio.open(directory / "valid.tif") as validity:
        if validity.dtypes != ("uint8",) or validity.nodata != 255:
            raise ValueError("SHAP validity dtype/NoData mismatch")
    feature_ids = [f["name"] for f in metadata["feature_schema"]] + ["base_value", "rf_score"]
    for name, feature_id in zip(
        [*metadata["factor_files"], "base.tif", "rf_score.tif"], feature_ids, strict=True
    ):
        with rasterio.open(directory / name) as source:
            tags = source.tags()
            if (
                tags.get("model_id") != metadata["model_id"]
                or tags.get("feature_id") != feature_id
                or tags.get("artifact_notice") != metadata["artifact_notice"]
            ):
                raise ValueError("SHAP raster identity tags mismatch")
    for name in ("rf_score", "valid"):
        if maps["input_provenance"][f"{name}_sha256"] != sha256(directory / f"{name}.tif"):
            raise ValueError("SHAP source payload mismatch")
    with (
        rasterio.open(maps_directory / "rf_score.tif") as score,
        rasterio.open(directory / "rf_score.tif") as original,
    ):
        for _, window in score.block_windows(1):
            a, b = (
                score.read(1, window=window, masked=True),
                original.read(1, window=window, masked=True),
            )
            if not np.array_equal(np.ma.getmaskarray(a), np.ma.getmaskarray(b)) or not np.allclose(
                a.compressed(), b.compressed(), atol=maps["max_score_cast_error"] + 1e-12, rtol=0
            ):
                raise ValueError("SHAP and mapped RF scores/masks differ")
    grid = metadata["grid"]
    from affine import Affine

    affine = Affine(*grid["transform"])
    height, width = grid["shape"]
    domain_zone = {
        "zone_id": metadata["city_id"],
        "city_id": metadata["city_id"],
        "kind": "polygon",
        "geometry": mapping(
            Polygon([affine * p for p in [(0, 0), (width, 0), (width, height), (0, height)]])
        ),
    }
    zones = metadata["zones"]
    if any(z["city_id"] != metadata["city_id"] for z in zones):
        raise ValueError("SHAP zone city mismatch")
    actual = aggregate_zones(
        directory, [domain_zone, *zones], grid["crs"], city_id=metadata["city_id"]
    )
    actual[0]["zone_kind"] = "city_domain"
    saved = read_json(directory / "zone-summaries.json")
    if len(saved) != len(actual):
        raise ValueError("SHAP zone summary count mismatch")
    tolerance = max(metadata["config"]["export_atol"] * 4, 1e-7)
    for row, computed in zip(saved, actual, strict=True):
        if row["provenance"]["experiment"] != metadata["experiment"]:
            raise ValueError("SHAP zone data_kind mismatch")
        _compare_summary(row, computed, tolerance)
    actual[0]["zone_kind"] = "analysis_domain"
    return metadata, actual[0]


def bundle_identity(maps, shap, training, boundary_records):
    return record_sha256(
        {
            "maps": maps,
            "shap": shap,
            "training": training,
            "boundaries": boundary_records,
            "ingestion_version": 1,
        }
    )
