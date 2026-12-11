"""Five-class Fisher/Jenks maps from verified RF scores and frozen splits."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path

import numpy as np
import rasterio
import yaml
from rasterio.enums import Resampling
from rasterio.shutil import copy as copy_raster
from rasterio.windows import Window

from src.model.baselines import COGConfig, SpatialSplit, validate_split
from src.model.random_forest import grid_sha256, load_model
from src.model.shap_explainability import (
    _metric_grid,
    _open_factors,
    _publish,
    _read_matrix,
    _windows,
    sha256,
    validate_spatial,
)

CLASS_NAMES = ("Very low", "Low", "Moderate", "High", "Very high")
INTERVAL_RULE = "[0,b1], (b1,b2], (b2,b3], (b3,b4], (b4,1]"


def _digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _json(path, value):
    Path(path).write_text(
        json.dumps(value, indent=2, allow_nan=False), encoding="utf-8"
    )


def _bounds(boundaries):
    result = np.asarray(boundaries)
    if (
        result.shape != (6,)
        or result.dtype.kind not in "iuf"
        or not np.isfinite(result).all()
        or result[0] != 0
        or result[-1] != 1
        or not (np.diff(result) > 0).all()
    ):
        raise ValueError(
            "Five classes require six strictly increasing boundaries from 0 to 1"
        )
    return result.astype(float)


def _scores(values, eligible=None, nodata=None):
    source = np.ma.asarray(values)
    if source.dtype.kind not in "iuf":
        raise ValueError("RF scores must be numeric")
    values = source.astype(float).filled(np.nan)
    valid = ~np.ma.getmaskarray(source) & np.isfinite(values)
    if nodata is not None:
        valid &= values != nodata
    if eligible is not None:
        eligible = np.asarray(eligible)
        if eligible.shape != values.shape or eligible.dtype.kind != "b":
            raise ValueError("Eligibility must be a matching boolean mask")
        valid &= eligible
    if ((values[valid] < 0) | (values[valid] > 1)).any():
        raise ValueError("Valid RF scores must lie in [0,1]")
    return values, valid


def classify_scores(values, boundaries, eligible=None, nodata=None):
    boundaries = _bounds(boundaries)
    values, valid = _scores(values, eligible, nodata)
    classes = np.zeros(values.shape, dtype="uint8")
    classes[valid] = np.searchsorted(boundaries[1:-1], values[valid], side="left") + 1
    return np.ma.array(classes, mask=~valid, fill_value=0)


def fit_jenks(values, *, max_unique, eligible=None, nodata=None):
    values, valid = _scores(values, eligible, nodata)
    values = values[valid]
    if not len(values):
        raise ValueError("No eligible scores for Jenks")
    unique, counts = np.unique(values, return_counts=True)
    u = len(unique)
    if u < 5:
        raise ValueError(
            f"Five Jenks classes require at least five unique scores; got {u}"
        )
    if type(max_unique) is not int or max_unique < 5 or u > max_unique:
        raise ValueError(
            "Exact Jenks unique-value resource limit exceeded; no approximation returned"
        )
    normalized = (unique - unique[0]) / (unique[-1] - unique[0])
    costs = np.full((6, u + 1), np.inf)
    previous = np.full((6, u + 1), -1, dtype=int)
    costs[0, 0] = 0.0
    means, mass, squared_deviations = np.zeros(u), np.zeros(u), np.zeros(u)
    for end in range(1, u + 1):
        weight = float(counts[end - 1])
        delta = normalized[end - 1] - means[:end]
        total = mass[:end] + weight
        squared_deviations[:end] += delta * delta * mass[:end] * weight / total
        means[:end] += delta * weight / total
        mass[:end] = total
        for classes in range(1, min(5, end) + 1):
            starts = np.arange(classes - 1, end)
            candidates = costs[classes - 1, starts] + squared_deviations[starts]
            best = int(np.argmin(candidates))
            costs[classes, end] = candidates[best]
            previous[classes, end] = starts[best]
    segments, end = [], u
    for classes in range(5, 0, -1):
        start = int(previous[classes, end])
        segments.append((start, end))
        end = start
    segments.reverse()
    cuts = []
    for _, end in segments[:-1]:
        left, right = unique[end - 1], unique[end]
        midpoint = left + (right - left) / 2
        if midpoint >= right:
            midpoint = np.nextafter(right, left)
        cuts.append(float(midpoint))
    boundaries = _bounds([0.0, *cuts, 1.0]).tolist()
    groups, objective = [], 0.0
    for start, end in segments:
        x, w = unique[start:end], counts[start:end]
        mean = float(np.average(x, weights=w))
        sse = float(np.sum(w * (x - mean) ** 2))
        objective += sse
        groups.append(
            {
                "minimum": float(x[0]),
                "maximum": float(x[-1]),
                "count": int(w.sum()),
                "mean": mean,
                "within_class_sse": sse,
            }
        )
    return {
        "method": "exact_fisher_jenks_weighted_unique_dp",
        "approximate": False,
        "boundaries": boundaries,
        "interval_rule": INTERVAL_RULE,
        "groups": groups,
        "fit_count": len(values),
        "unique_scores": u,
        "excluded_count": int(valid.size - valid.sum()),
        "within_class_sse": objective,
        "max_unique": max_unique,
        "boundary_convention": "midpoint of each optimal inter-class gap; right-closed",
        "complexity": "O(5*u^2) time and O(5*u) memory; exact frequencies; no sampling",
    }


def _classification(result, domain, seed):
    record = {
        "format_version": 1,
        "classification_version": "tg22-jenks-v1",
        "jenks": result,
        "boundaries": result["boundaries"],
        "interval_rule": INTERVAL_RULE,
        "class_names": list(CLASS_NAMES),
        "fitting_domain": domain,
        "seed": seed,
        "seed_usage": "recorded; exact DP has no random operations",
    }
    record["classification_id"] = _digest(record)
    return record


def _validate_classification(record):
    content = {k: v for k, v in record.items() if k != "classification_id"}
    if record.get("format_version") != 1 or record.get("classification_id") != _digest(
        content
    ):
        raise ValueError("Classification checksum/version mismatch")
    _bounds(record["boundaries"])
    if (
        record["interval_rule"] != INTERVAL_RULE
        or record["class_names"] != list(CLASS_NAMES)
        or record["jenks"]["boundaries"] != record["boundaries"]
    ):
        raise ValueError("Classification rule/schema mismatch")
    if (
        record["jenks"]["method"] != "exact_fisher_jenks_weighted_unique_dp"
        or record["jenks"]["approximate"] is not False
    ):
        raise ValueError("Unsupported classification algorithm")
    if record["fitting_domain"]["mode"] != "training_eligible_points":
        raise ValueError("Unsupported classification fitting provenance")
    return record


def save_breaks(path, record):
    _validate_classification(record)
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".jenks-", dir=path.parent) as temporary:
        payload = Path(temporary) / "breaks.json"
        _json(payload, record)
        os.link(payload, path)


def load_breaks(path):
    return _validate_classification(json.loads(Path(path).read_text(encoding="utf-8")))


@dataclass(frozen=True)
class MapContext:
    city_id: str
    run_id: str
    grid_id: str

    def __post_init__(self):
        if any(
            not isinstance(value, str) or not value.strip()
            for value in asdict(self).values()
        ):
            raise ValueError("Supply canonical city_id, run_id and pipeline grid_id")
        if self.city_id.strip().casefold() == "astana":
            raise ValueError("Astana is excluded from current project scope")


@dataclass(frozen=True)
class MapConfig:
    fitting_domain: str
    seed: int
    max_unique: int
    window_size: int
    blocksize: int
    compression: str
    score_dtype: str
    palette: tuple[str, ...]
    preview: bool = True
    allow_cross_model_fixed: bool = False
    approval_reference: str | None = None

    def __post_init__(self):
        if self.fitting_domain not in {"training_eligible_points", "fixed_breaks"}:
            raise ValueError(
                "Select training_eligible_points or fixed_breaks explicitly"
            )
        if type(self.seed) is not int or not 0 <= self.seed < 2**32:
            raise ValueError("Supply fixed integer seed")
        if (
            type(self.max_unique) is not int
            or self.max_unique < 5
            or type(self.window_size) is not int
            or self.window_size < 1
        ):
            raise ValueError(
                "Supply positive window and exact unique-value budget >= 5"
            )
        if (
            type(self.blocksize) is not int
            or self.blocksize < 128
            or self.blocksize % 16
        ):
            raise ValueError("COG blocksize must be a multiple of 16 and >= 128")
        if self.compression not in {
            "DEFLATE",
            "LZW",
            "ZSTD",
        } or self.score_dtype not in {"float32", "float64"}:
            raise ValueError("Use lossless COG compression and float32/float64 score")
        if len(self.palette) != 5 or any(
            not isinstance(c, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", c) is None
            for c in self.palette
        ):
            raise ValueError("Supply five configurable #RRGGBB colours")
        if self.allow_cross_model_fixed and (
            not isinstance(self.approval_reference, str)
            or not self.approval_reference.strip()
        ):
            raise ValueError(
                "Cross-model fixed breaks require an explicit approval reference"
            )


def _verify(directory, kind):
    directory = Path(directory)
    try:
        complete = json.loads((directory / "COMPLETE.json").read_text(encoding="utf-8"))
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if (
            complete["format_version"] != 1
            or manifest["format_version"] != 1
            or manifest["kind"] != kind
            or sha256(directory / "manifest.json") != complete["manifest_sha256"]
        ):
            raise ValueError("Map bundle completion/version/kind mismatch")
        for name, checksum in manifest["files"].items():
            if (
                Path(name).name != name
                or (directory / name).is_symlink()
                or sha256(directory / name) != checksum
            ):
                raise ValueError("Map bundle checksum/path mismatch")
        if {p.name for p in directory.iterdir()} != set(manifest["files"]) | {
            "manifest.json",
            "COMPLETE.json",
        }:
            raise ValueError("Map bundle file set mismatch")
        return json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("Incomplete or corrupt map bundle") from error


def _grid_metadata(source):
    return {
        "crs": source.crs.to_string(),
        "transform": list(source.transform)[:6],
        "shape": list(source.shape),
        "width": source.width,
        "height": source.height,
        "bounds": list(source.bounds),
        "resolution": list(source.res),
        "pixel_area_m2": abs(
            source.transform.a * source.transform.e
            - source.transform.b * source.transform.d
        ),
    }


def _check_grid(source, expected):
    for key in ("crs", "transform", "shape"):
        if _grid_metadata(source)[key] != expected[key]:
            raise ValueError(
                f"Grid differs from expected pipeline/training grid: {key}"
            )


def _cog(source, destination, config, categorical):
    options = COGConfig(
        compression=config.compression,
        blocksize=config.blocksize,
        overview_resampling="NEAREST" if categorical else "AVERAGE",
    )
    copy_raster(
        str(source),
        str(destination),
        driver="COG",
        COMPRESS=options.compression,
        BLOCKSIZE=options.blocksize,
        OVERVIEW_RESAMPLING=options.overview_resampling,
        BIGTIFF="IF_SAFER",
        NUM_THREADS="1",
    )
    return _check_cog(destination, config, categorical)


def _check_cog(path, config, categorical):
    with rasterio.Env(GDAL_CACHEMAX=64 * 1024 * 1024), rasterio.open(path) as source:
        if (
            source.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG"
            or not source.profile.get("tiled")
            or source.block_shapes != [(config.blocksize, config.blocksize)]
            or source.compression.value.upper() != config.compression
        ):
            raise ValueError("Output is not the required tiled/lossless COG")
        overviews = source.overviews(1)
        if max(source.shape) > config.blocksize and not overviews:
            raise ValueError("COG is missing required overviews")
        if source.tags().get("overview_resampling") != (
            "NEAREST" if categorical else "AVERAGE"
        ):
            raise ValueError("Unexpected overview resampling contract")
        if source.count != 1:
            raise ValueError("Expected single-band COG")
        if overviews:
            # Rebuild from full resolution, explicitly ignoring source overviews.
            # Compare the stored overview pixels, not a caller-controlled tag.
            # GDAL cache and Python reads are bounded; temporary disk is O(raster).
            with tempfile.TemporaryDirectory(prefix=".cog-check-") as temporary:
                expected = Path(temporary) / "reference.tif"
                with rasterio.Env(GDAL_CACHEMAX=64 * 1024 * 1024):
                    copy_raster(
                        str(path),
                        str(expected),
                        driver="COG",
                        COMPRESS=config.compression,
                        BLOCKSIZE=config.blocksize,
                        OVERVIEWS="IGNORE_EXISTING",
                        OVERVIEW_COUNT=len(overviews),
                        OVERVIEW_RESAMPLING="NEAREST" if categorical else "AVERAGE",
                        NUM_THREADS="1",
                        BIGTIFF="IF_SAFER",
                    )
                for level in range(len(overviews)):
                    with (
                        rasterio.open(path, overview_level=level) as actual,
                        rasterio.open(expected, overview_level=level) as rebuilt,
                    ):
                        if actual.shape != rebuilt.shape:
                            raise ValueError("COG overview dimensions mismatch")
                        for window in _windows(actual, config.blocksize):
                            values = actual.read(1, window=window)
                            if not np.array_equal(
                                values, rebuilt.read(1, window=window)
                            ):
                                raise ValueError(
                                    "COG overview pixels/content differ from required resampling"
                                )
                            if (
                                categorical
                                and not np.isin(values, (0, 1, 2, 3, 4, 5, 255)).all()
                            ):
                                raise ValueError(
                                    "Categorical overview contains invalid IDs"
                                )
        return {
            "layout": "COG",
            "tiled": True,
            "block_shapes": [list(s) for s in source.block_shapes],
            "compression": source.compression.value,
            "overviews": overviews,
            "overview_resampling": "NEAREST" if categorical else "AVERAGE",
            "overview_pixels_verified": True,
            "dtype": source.dtypes[0],
            "nodata": source.nodata,
        }


def _stage_score(
    score_path, valid_path, raw_directory, config, model_id, notice, expected_grid=None
):
    with rasterio.open(score_path) as score, rasterio.open(valid_path) as mask:
        _metric_grid([score, mask])
        if expected_grid is not None:
            _check_grid(score, expected_grid)
        grid = _grid_metadata(score)
        profile = {
            "driver": "GTiff",
            "width": score.width,
            "height": score.height,
            "count": 1,
            "crs": score.crs,
            "transform": score.transform,
            "dtype": config.score_dtype,
            "nodata": -9999.0,
        }
        count, maximum_cast_error = 0, 0.0
        with (
            rasterio.open(raw_directory / "rf_score.tif", "w", **profile) as target,
            rasterio.open(
                raw_directory / "valid.tif",
                "w",
                **{**profile, "dtype": "uint8", "nodata": 255},
            ) as valid_target,
        ):
            target.update_tags(
                units="class_1_rf_score",
                model_id=model_id,
                artifact_notice=notice,
                overview_resampling="AVERAGE",
            )
            valid_target.update_tags(units="eligibility", overview_resampling="NEAREST")
            for window in _windows(score, config.window_size):
                allowed = mask.read(1, window=window, masked=True)
                if not np.isin(allowed.compressed(), (0, 1)).all():
                    raise ValueError("Valid mask must contain 0/1 or masked NoData")
                values, eligible = _scores(
                    score.read(1, window=window, masked=True),
                    ~np.ma.getmaskarray(allowed) & (allowed.data == 1),
                )
                encoded = np.full(values.shape, -9999.0, dtype=config.score_dtype)
                encoded[eligible] = values[eligible]
                if eligible.any():
                    maximum_cast_error = max(
                        maximum_cast_error,
                        float(
                            np.max(
                                np.abs(
                                    encoded[eligible].astype(float) - values[eligible]
                                )
                            )
                        ),
                    )
                target.write(encoded, 1, window=window)
                valid_target.write(eligible.astype("uint8"), 1, window=window)
                count += int(eligible.sum())
        if count == 0:
            raise ValueError("No eligible scores in map domain")
        return grid, count, maximum_cast_error


def _training_classification(model, encoded_score, encoded_mask, config, source_hashes):
    records = model.metadata["split"]
    train = np.array(
        [i for i, r in enumerate(records) if r["split"] == "train"], dtype=int
    )
    test = np.array(
        [i for i, r in enumerate(records) if r["split"] == "test"], dtype=int
    )
    validate_split(
        SpatialSplit(train, test),
        np.array([r["block_id"] for r in records]),
        np.array([r["label"] for r in records]),
    )
    if len({r["sample_id"] for r in records}) != len(records):
        raise ValueError("Frozen split contains duplicate IDs")
    test_pixels = {(records[i]["row"], records[i]["column"]) for i in test}
    used, excluded, pixels, values = [], [], set(), []
    with rasterio.open(encoded_score) as score, rasterio.open(encoded_mask) as mask:
        _check_grid(score, model.metadata["spatial_protocol"])
        for index in sorted(train, key=lambda i: records[i]["sample_id"]):
            record = records[index]
            pixel = (record["row"], record["column"])
            if pixel in test_pixels:
                raise ValueError("Train/holdout cells overlap; refusing Jenks fitting")
            if not 0 <= pixel[0] < score.height or not 0 <= pixel[1] < score.width:
                raise ValueError("Train cell is outside the score grid")
            window = Window(pixel[1], pixel[0], 1, 1)
            eligible = mask.read(1, window=window)[0, 0] == 1
            if not eligible:
                excluded.append(record["sample_id"])
                continue
            used.append(record["sample_id"])
            if pixel not in pixels:
                pixels.add(pixel)
                values.append(float(score.read(1, window=window)[0, 0]))
    result = fit_jenks(np.array(values), max_unique=config.max_unique)
    domain = {
        "mode": "training_eligible_points",
        "model_id": sha256_model(model),
        "split_id": _digest(records),
        "training_ids": used,
        "excluded_training_ids": excluded,
        "unique_training_pixels": len(pixels),
        "pixel_weighting": "one per eligible occupied training cell; duplicate IDs in a cell deduplicated",
        "fit_scores_sha256": _digest(values),
        "source_raster_hashes": source_hashes,
        "encoded_score_dtype": config.score_dtype,
    }
    return _classification(result, domain, config.seed)


def sha256_model(model):
    return model._maps_model_id


def _load_rf(directory):
    model = load_model(directory)
    model._maps_model_id = sha256(Path(directory) / "model.joblib")
    return model


def _source(bundle, model):
    bundle = Path(bundle).resolve()
    marker = _read_json(bundle / "manifest.json")
    if marker.get("kind") == "spatial":
        metadata = validate_spatial(bundle)["metadata"]
        kind = "verified_task81_spatial"
    elif marker.get("kind") == "rf_score":
        metadata = _verify(bundle, "rf_score")
        kind = "direct_rf_inference"
    else:
        raise ValueError("Supply a completed SHAP spatial or RF score bundle")
    if metadata["model_id"] != sha256_model(model):
        raise ValueError("Score bundle model identifier differs from loaded RF")
    if metadata.get("experiment") != model.metadata["experiment"]:
        raise ValueError("Score bundle experiment/data_kind differs from loaded RF")
    notice = (
        "SYNTHETIC SOFTWARE TEST"
        if model.metadata["experiment"]["data_kind"] == "synthetic_test"
        else "real_inputs_as_declared"
    )
    if metadata.get("artifact_notice") != notice:
        raise ValueError(
            "Score bundle artifact_notice differs from experiment/data_kind"
        )
    if metadata.get("split_id") != _digest(model.metadata["split"]):
        raise ValueError("Score bundle split_id differs from loaded RF")
    if metadata.get("feature_schema") != json.loads(
        json.dumps([asdict(f) for f in model.features])
    ):
        raise ValueError("Score bundle feature schema/order differs from loaded RF")
    if (
        metadata.get("positive_class") != 1
        or metadata.get("output_space") != "class_1_rf_score"
    ):
        raise ValueError("Score bundle score semantics differ from class-1 RF")
    if any(
        not isinstance(metadata.get(k), str) or not metadata[k].strip()
        for k in ("city_id", "run_id", "grid_id")
    ):
        raise ValueError(
            "Source requires city_id/run_id/grid_id; regenerate legacy export explicitly"
        )
    with rasterio.open(bundle / "rf_score.tif") as source:
        _check_grid(source, metadata["grid"])
        geometry_id = grid_sha256(
            source.crs.to_string(), source.transform, source.shape
        )
        if metadata.get("grid_sha256") != geometry_id:
            raise ValueError("Source grid_sha256 differs from actual grid geometry")
    return metadata, {
        "kind": kind,
        "manifest_sha256": sha256(bundle / "manifest.json"),
        "rf_score_sha256": sha256(bundle / "rf_score.tif"),
        "valid_sha256": sha256(bundle / "valid.tif"),
    }


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("Incomplete or corrupt JSON artifact") from error


def _legend(classification, counts, area, palette):
    boundaries, valid = classification["boundaries"], int(np.sum(counts))
    return [
        {
            "class_id": i + 1,
            "name": CLASS_NAMES[i],
            "lower_bound": boundaries[i],
            "upper_bound": boundaries[i + 1],
            "lower_inclusive": i == 0,
            "upper_inclusive": True,
            "pixel_count": int(counts[i]),
            "area_m2": int(counts[i]) * area,
            "valid_fraction": int(counts[i]) / valid if valid else None,
            "colour": palette[i],
            "units": "dimensionless_susceptibility_class",
        }
        for i in range(5)
    ]


def _class_raster(raw, classification, config, model_id, notice):
    counts = np.zeros(5, dtype=np.int64)
    with (
        rasterio.open(raw / "rf_score.tif") as score,
        rasterio.open(
            raw / "classes.tif", "w", **{**score.profile, "dtype": "uint8", "nodata": 0}
        ) as classes,
    ):
        classes.update_tags(
            units="susceptibility_class",
            classification_id=classification["classification_id"],
            model_id=model_id,
            artifact_notice=notice,
            overview_resampling="NEAREST",
        )
        colours = {
            0: (0, 0, 0, 0),
            **{
                i + 1: tuple(bytes.fromhex(colour[1:])) + (255,)
                for i, colour in enumerate(config.palette)
            },
        }
        classes.write_colormap(1, colours)
        for window in _windows(score, config.window_size):
            result = classify_scores(
                score.read(1, window=window, masked=True), classification["boundaries"]
            )
            data = result.filled(0)
            counts += np.bincount(data.ravel(), minlength=6)[1:6]
            classes.write(data, 1, window=window)
    return counts


def _verify_map_files(directory, metadata):
    directory = Path(directory)
    config = MapConfig(**metadata["config"])
    classification = load_breaks(directory / "breaks.json")
    if metadata["classification_id"] != classification["classification_id"]:
        raise ValueError("Map classification identifier mismatch")
    legend = _read_json(directory / "legend.json")
    counts = np.zeros(5, dtype=np.int64)
    with (
        rasterio.open(directory / "rf_score.tif") as score,
        rasterio.open(directory / "classes.tif") as classes,
        rasterio.open(directory / "valid.tif") as mask,
    ):
        _metric_grid([score, classes, mask])
        _check_grid(score, metadata["grid"])
        if _grid_metadata(score) != metadata["grid"]:
            raise ValueError("Map grid/extent/area metadata mismatch")
        if (
            score.dtypes != (config.score_dtype,)
            or score.nodata != -9999
            or classes.dtypes != ("uint8",)
            or classes.nodata != 0
            or mask.dtypes != ("uint8",)
            or mask.nodata != 255
        ):
            raise ValueError("Map dtype/NoData contract mismatch")
        if (
            score.tags().get("units") != "class_1_rf_score"
            or classes.tags().get("units") != "susceptibility_class"
            or mask.tags().get("units") != "eligibility"
        ):
            raise ValueError("Map unit contract mismatch")
        colours = classes.colormap(1)
        if any(
            tuple(colours[i + 1][:3]) != tuple(bytes.fromhex(colour[1:]))
            for i, colour in enumerate(config.palette)
        ):
            raise ValueError("Categorical COG palette differs from legend")
        for window in _windows(score, config.window_size):
            values = score.read(1, window=window, masked=True)
            valid = mask.read(1, window=window)
            if not np.isin(valid, (0, 1)).all() or not np.array_equal(
                valid == 1, ~np.ma.getmaskarray(values)
            ):
                raise ValueError("Map validity and score masks differ")
            expected = classify_scores(values, classification["boundaries"]).filled(0)
            actual = classes.read(1, window=window)
            if not np.array_equal(expected, actual):
                raise ValueError("Continuous/classified maps disagree")
            counts += np.bincount(actual.ravel(), minlength=6)[1:6]
    if (
        legend
        != _legend(
            classification, counts, metadata["grid"]["pixel_area_m2"], config.palette
        )
        or counts.tolist() != metadata["class_pixel_counts"]
    ):
        raise ValueError("Map legend/statistics mismatch")
    if int(counts.sum()) != metadata["coverage"]["valid_cells"]:
        raise ValueError("Map coverage count mismatch")
    total = metadata["grid"]["width"] * metadata["grid"]["height"]
    valid, area = int(counts.sum()), metadata["grid"]["pixel_area_m2"]
    if metadata["coverage"] != {
        "domain_cells": total,
        "valid_cells": valid,
        "nodata_cells": total - valid,
        "domain_area_m2": total * area,
        "valid_area_m2": valid * area,
        "nodata_area_m2": (total - valid) * area,
        "valid_fraction": valid / total,
    }:
        raise ValueError("Map area/coverage statistics mismatch")
    return {
        name: _check_cog(directory / name, config, name != "rf_score.tif")
        for name in ("rf_score.tif", "classes.tif", "valid.tif")
    }


def verify_maps(directory):
    metadata = _verify(directory, "susceptibility_maps")
    return {"metadata": metadata, "cog_checks": _verify_map_files(directory, metadata)}


def _preview(directory, metadata, legend):
    from PIL import Image, ImageDraw, ImageFont

    with rasterio.open(directory / "classes.tif") as source:
        factor = min(560 / source.width, 450 / source.height)
        width, height = (
            max(1, int(source.width * factor)),
            max(1, int(source.height * factor)),
        )
        values = source.read(
            1, out_shape=(height, width), resampling=Resampling.nearest
        )
    lookup = np.array(
        [(210, 214, 220), *[tuple(bytes.fromhex(row["colour"][1:])) for row in legend]],
        dtype="uint8",
    )
    image = Image.new("RGB", (1180, 650), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 20)
        title = ImageFont.truetype("arialbd.ttf", 25)
    except OSError:
        font, title = ImageFont.load_default(size=20), ImageFont.load_default(size=25)
    draw.text((30, 20), metadata["artifact_notice"], font=title, fill=(160, 25, 25))
    draw.text(
        (30, 60),
        "RF susceptibility / exact Fisher-Jenks / preliminary palette",
        font=font,
        fill="black",
    )
    draw.text(
        (30, 95),
        f"{metadata['city_id']} | pixel-grid diagnostic; no basemap",
        font=font,
        fill="black",
    )
    image.paste(Image.fromarray(lookup[values]), (30 + (560 - width) // 2, 155))
    for i, row in enumerate(legend):
        y = 160 + i * 75
        draw.rectangle((640, y, 680, y + 30), fill=row["colour"])
        bracket = "[" if row["lower_inclusive"] else "("
        draw.text(
            (700, y - 2),
            f"{row['class_id']}  {row['name']}  {bracket}{row['lower_bound']:.6g}, {row['upper_bound']:.6g}]",
            font=font,
            fill="black",
        )
        draw.text(
            (700, y + 26),
            f"{row['pixel_count']} cells | {row['area_m2']:.0f} m2",
            font=font,
            fill=(70, 70, 70),
        )
    draw.rectangle((640, 550, 680, 578), fill=(210, 214, 220))
    draw.text((700, 550), "NoData / excluded", font=font, fill="black")
    draw.text(
        (30, 615),
        f"Coverage: {metadata['coverage']['valid_fraction']:.2%} | score is uncalibrated; exact boundaries in breaks.json",
        font=font,
        fill="black",
    )
    image.save(directory / "diagnostic.png")


def build_maps(
    model_directory,
    score_bundle,
    directory,
    config,
    context,
    *,
    fixed_breaks=None,
    expected_grid=None,
):
    output = Path(directory).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    model = _load_rf(model_directory)
    source_metadata, hashes = _source(score_bundle, model)
    for key in ("city_id", "grid_id"):
        if source_metadata[key] != getattr(context, key):
            raise ValueError(f"{key} differs from source score bundle")
    if config.fitting_domain == "training_eligible_points" and model.metadata.get(
        "training_context"
    ):
        for key in ("city_id", "grid_id"):
            if model.metadata["training_context"][key] != getattr(context, key):
                raise ValueError(
                    f"Jenks training {key} differs from model training context"
                )
    notice = (
        "SYNTHETIC SOFTWARE TEST"
        if model.metadata["experiment"]["data_kind"] == "synthetic_test"
        else "real_inputs_as_declared"
    )
    if config.fitting_domain == "fixed_breaks":
        if fixed_breaks is None:
            raise ValueError("Supply previously saved breaks for fixed_breaks mode")
        classification = load_breaks(fixed_breaks)
        if (
            classification["fitting_domain"]["model_id"] != sha256_model(model)
            and not config.allow_cross_model_fixed
        ):
            raise ValueError(
                "Fixed breaks belong to another model; explicit approved transfer required"
            )
    elif fixed_breaks is not None:
        raise ValueError("Training fitting cannot receive fixed breaks")
    with tempfile.TemporaryDirectory(prefix=".maps-", dir=output.parent) as temporary:
        temporary = Path(temporary)
        raw, payload = temporary / "raw", temporary / "payload"
        raw.mkdir()
        payload.mkdir()
        grid, count, cast_error = _stage_score(
            Path(score_bundle) / "rf_score.tif",
            Path(score_bundle) / "valid.tif",
            raw,
            config,
            sha256_model(model),
            notice,
            expected_grid,
        )
        if config.fitting_domain == "training_eligible_points":
            classification = _training_classification(
                model, raw / "rf_score.tif", raw / "valid.tif", config, hashes
            )
        counts = _class_raster(raw, classification, config, sha256_model(model), notice)
        checks = {
            name: _cog(raw / name, payload / name, config, name != "rf_score.tif")
            for name in ("rf_score.tif", "classes.tif", "valid.tif")
        }
        with (
            rasterio.open(raw / "rf_score.tif") as before,
            rasterio.open(payload / "rf_score.tif") as after,
        ):
            for window in _windows(before, config.window_size):
                if not np.array_equal(
                    before.read(1, window=window), after.read(1, window=window)
                ):
                    raise ValueError("COG roundtrip changed continuous scores")
        legend = _legend(classification, counts, grid["pixel_area_m2"], config.palette)
        _json(payload / "breaks.json", classification)
        _json(payload / "legend.json", legend)
        with (payload / "class-statistics.csv").open(
            "x", newline="", encoding="utf-8"
        ) as file:
            writer = csv.DictWriter(file, fieldnames=list(legend[0]))
            writer.writeheader()
            writer.writerows(legend)
        total = grid["width"] * grid["height"]
        coverage = {
            "domain_cells": total,
            "valid_cells": count,
            "nodata_cells": total - count,
            "domain_area_m2": total * grid["pixel_area_m2"],
            "valid_area_m2": count * grid["pixel_area_m2"],
            "nodata_area_m2": (total - count) * grid["pixel_area_m2"],
            "valid_fraction": count / total,
        }
        metadata = {
            "format_version": 1,
            "kind": "susceptibility_maps",
            **asdict(context),
            "model_id": sha256_model(model),
            "split_id": _digest(model.metadata["split"]),
            "classification_id": classification["classification_id"],
            "classification_version": classification["classification_version"],
            "application_mode": config.fitting_domain,
            "config": asdict(config),
            "grid": grid,
            "grid_sha256": source_metadata["grid_sha256"],
            "source_context": {
                k: source_metadata[k] for k in ("city_id", "run_id", "grid_id")
            },
            "feature_schema": source_metadata["feature_schema"],
            "positive_class": 1,
            "output_space": "class_1_rf_score",
            "coverage": coverage,
            "class_pixel_counts": counts.tolist(),
            "palette_status": "provisional_configurable",
            "artifact_notice": notice,
            "experiment": model.metadata["experiment"],
            "units": {
                "rf_score.tif": "class_1_rf_score",
                "classes.tif": "susceptibility_class",
                "valid.tif": "eligibility",
            },
            "score_semantics": "uncalibrated class-1 RF sampling score, not future flood probability",
            "fitting_domain": classification["fitting_domain"],
            "input_provenance": hashes,
            "max_score_cast_error": cast_error,
            "cog_checks": checks,
            "versions": {p: version(p) for p in ("numpy", "rasterio", "Pillow")},
            "gdal_version": rasterio.__gdal_version__,
            "high_very_high_statistic": "area of classes 4/5 only; not observed flood-area capture",
        }
        _verify_map_files(payload, metadata)
        if config.preview:
            _preview(payload, metadata, legend)
        _publish(payload, output, metadata, "susceptibility_maps")
    return metadata


def infer_rf_scores(
    model_directory,
    paths,
    eligible_mask,
    directory,
    config,
    context,
    *,
    expected_grid=None,
):
    output = Path(directory).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    model = _load_rf(model_directory)
    notice = (
        "SYNTHETIC SOFTWARE TEST"
        if model.metadata["experiment"]["data_kind"] == "synthetic_test"
        else "real_inputs_as_declared"
    )
    with (
        tempfile.TemporaryDirectory(
            prefix=".rf-score-", dir=output.parent
        ) as temporary,
        _open_factors(paths, model.features) as sources,
        rasterio.open(eligible_mask) as mask,
    ):
        _metric_grid([*sources, mask])
        reference = sources[0]
        if expected_grid is not None:
            _check_grid(reference, expected_grid)
        root = Path(temporary)
        raw, payload = root / "raw", root / "payload"
        raw.mkdir()
        payload.mkdir()
        profile = {
            "driver": "GTiff",
            "width": reference.width,
            "height": reference.height,
            "count": 1,
            "crs": reference.crs,
            "transform": reference.transform,
            "dtype": config.score_dtype,
            "nodata": -9999.0,
        }
        count, max_cast = 0, 0.0
        with (
            rasterio.open(raw / "rf_score.tif", "w", **profile) as target,
            rasterio.open(
                raw / "valid.tif", "w", **{**profile, "dtype": "uint8", "nodata": 255}
            ) as valid_target,
        ):
            target.update_tags(
                units="class_1_rf_score",
                model_id=sha256_model(model),
                artifact_notice=notice,
                overview_resampling="AVERAGE",
            )
            valid_target.update_tags(units="eligibility", overview_resampling="NEAREST")
            for window in _windows(reference, config.window_size):
                values = _read_matrix(sources, window)
                allowed = mask.read(1, window=window, masked=True)
                if not np.isin(allowed.compressed(), (0, 1)).all():
                    raise ValueError(
                        "Eligibility mask must contain 0/1 or masked NoData"
                    )
                domain = (~np.ma.getmaskarray(allowed) & (allowed.data == 1)).ravel()
                finite = np.isfinite(values)
                if (
                    model.missing == "error"
                    and (domain & finite.any(axis=1) & ~finite.all(axis=1)).any()
                ):
                    raise ValueError("Missing predictors under saved error policy")
                valid = domain & (
                    finite.any(axis=1)
                    if model.missing == "impute"
                    else finite.all(axis=1)
                )
                encoded = np.full(len(values), -9999.0, dtype=config.score_dtype)
                if valid.any():
                    scores = model.score(
                        {f.name: values[valid, i] for i, f in enumerate(model.features)}
                    )
                    _scores(scores)
                    encoded[valid] = scores
                    max_cast = max(
                        max_cast,
                        float(np.max(np.abs(encoded[valid].astype(float) - scores))),
                    )
                shape_ = (int(window.height), int(window.width))
                target.write(encoded.reshape(shape_), 1, window=window)
                valid_target.write(
                    valid.astype("uint8").reshape(shape_), 1, window=window
                )
                count += int(valid.sum())
        if not count:
            raise ValueError("No eligible RF inference cells")
        checks = {
            name: _cog(raw / name, payload / name, config, name == "valid.tif")
            for name in ("rf_score.tif", "valid.tif")
        }
        metadata = {
            "kind": "rf_score",
            **asdict(context),
            "model_id": sha256_model(model),
            "split_id": _digest(model.metadata["split"]),
            "feature_schema": [asdict(f) for f in model.features],
            "positive_class": 1,
            "output_space": "class_1_rf_score",
            "score_semantics": model.metadata["score_semantics"],
            "grid": _grid_metadata(reference),
            "grid_sha256": grid_sha256(
                reference.crs.to_string(), reference.transform, reference.shape
            ),
            "valid_cells": count,
            "max_score_cast_error": max_cast,
            "artifact_notice": notice,
            "experiment": model.metadata["experiment"],
            "cog_checks": checks,
            "source_files": [
                {"feature_id": k, "sha256": sha256(p)} for k, p in paths.items()
            ],
            "eligible_mask_sha256": sha256(eligible_mask),
            "config": asdict(config),
        }
        _publish(payload, output, metadata, "rf_score")
    return metadata


def run_from_config(config_path):
    path = Path(config_path).resolve()
    raw = _read_yaml(path)
    if set(raw) - {
        "model_directory",
        "score_bundle",
        "output_directory",
        "maps",
        "context",
        "fixed_breaks",
        "expected_grid",
    }:
        raise ValueError("Unknown susceptibility-map configuration keys")

    def resolve(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Supply non-empty local paths")
        return (path.parent / value).resolve()

    return build_maps(
        resolve(raw["model_directory"]),
        resolve(raw["score_bundle"]),
        resolve(raw["output_directory"]),
        MapConfig(**raw["maps"]),
        MapContext(**raw["context"]),
        fixed_breaks=resolve(raw["fixed_breaks"]) if raw.get("fixed_breaks") else None,
        expected_grid=raw.get("expected_grid"),
    )


def _read_yaml(path):
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError("Supply a YAML configuration mapping")
    return raw


def main():
    parser = argparse.ArgumentParser(
        description="Task #82 exact Jenks susceptibility COG maps"
    )
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run_from_config(args.config)
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "classification_id": result["classification_id"],
                "class_pixel_counts": result["class_pixel_counts"],
                "coverage": result["coverage"],
            }
        )
    )


if __name__ == "__main__":
    main()
