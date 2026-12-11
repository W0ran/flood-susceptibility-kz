"""TreeSHAP for a fitted TG-22 RF, with streaming spatial explanations."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import rasterio
import shap
import yaml
from rasterio.crs import CRS
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely import get_coordinates
from shapely.geometry import shape
from sklearn.ensemble import RandomForestClassifier

from src.model.baselines import RasterLayer, check_raster_grids
from src.model.random_forest import (
    feature_matrix,
    grid_sha256,
    load_model,
    record_sha256,
)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json(path, value):
    Path(path).write_text(
        json.dumps(value, indent=2, allow_nan=False), encoding="utf-8"
    )


@dataclass(frozen=True)
class SHAPConfig:
    feature_perturbation: str
    model_output: str
    background_selection: str
    background_size: int
    seed: int
    batch_size: int
    atol: float
    rtol: float
    export_atol: float

    def __post_init__(self):
        if self.feature_perturbation not in {"interventional", "tree_path_dependent"}:
            raise ValueError("Choose explicit interventional or tree_path_dependent")
        if self.model_output not in {"raw", "probability"}:
            raise ValueError(
                "Only RF class-score raw/probability outputs are supported"
            )
        if self.feature_perturbation == "tree_path_dependent":
            if (
                self.model_output != "raw"
                or self.background_selection != "none"
                or self.background_size != 0
            ):
                raise ValueError(
                    "Path-dependent RF requires raw output and no external background"
                )
        elif (
            self.background_selection != "seeded_train_sample"
            or type(self.background_size) is not int
            or self.background_size < 1
        ):
            raise ValueError(
                "Interventional SHAP requires seeded_train_sample and positive size"
            )
        if type(self.seed) is not int or not 0 <= self.seed < 2**32:
            raise ValueError("Supply a fixed integer seed")
        if type(self.batch_size) is not int or self.batch_size < 1:
            raise ValueError("batch_size must be positive")
        if any(
            not np.isfinite(v) or v < 0
            for v in (self.atol, self.rtol, self.export_atol)
        ):
            raise ValueError("Additivity tolerances must be finite and non-negative")


@dataclass(frozen=True)
class SpatialConfig:
    window_size: int
    dtype: str
    nodata: float

    def __post_init__(self):
        if type(self.window_size) is not int or self.window_size < 1:
            raise ValueError("window_size must be positive")
        if self.dtype not in {"float32", "float64"} or not np.isfinite(self.nodata):
            raise ValueError("Supply float32/float64 and finite NoData")
        if abs(self.nodata) > np.finfo(self.dtype).max:
            raise ValueError("NoData cannot be represented in output dtype")


def _grid(source):
    if (
        source.count != 1
        or source.crs is None
        or np.dtype(source.dtypes[0]).kind not in "iuf"
    ):
        raise ValueError("Expected numeric single-band raster with CRS")
    return RasterLayer(
        np.broadcast_to(np.int8(0), source.shape), source.crs, source.transform
    )


def _metric_grid(sources):
    reference = check_raster_grids([_grid(s) for s in sources])
    if not reference.crs.is_projected or reference.crs.linear_units.lower() not in {
        "metre",
        "meter",
    }:
        raise ValueError("Spatial coverage requires a projected metric CRS")
    return reference


@contextmanager
def _open_factors(paths, features):
    if list(paths) != [f.name for f in features]:
        raise ValueError("Raster feature names/order differ from saved schema")
    with ExitStack() as stack:
        sources = [stack.enter_context(rasterio.open(p)) for p in paths.values()]
        _metric_grid(sources)
        yield sources


def _read_matrix(sources, window):
    columns = []
    for source in sources:
        values = (
            source.read(1, window=window, masked=True)
            .astype(float)
            .filled(np.nan)
            .ravel()
        )
        values[~np.isfinite(values)] = np.nan
        columns.append(values)
    return np.column_stack(columns)


def _mapping(model):
    preprocessor = model.pipeline.named_steps["preprocess"]
    names = model.transformed_feature_names
    mapping = np.full(len(names), -1, dtype=int)
    for i, feature in enumerate(model.features):
        key = f"feature_{i}"
        entries = [entry for entry in preprocessor.transformers_ if entry[0] == key]
        if len(entries) != 1 or list(entries[0][2]) != [i]:
            raise ValueError("Unsupported fitted feature transformer mapping")
        section = preprocessor.output_indices_[key]
        expected = 1 if feature.categories is None else len(feature.categories)
        if section.stop - section.start != expected or (mapping[section] != -1).any():
            raise ValueError("Transformed feature dimensions differ from saved schema")
        mapping[section] = i
    if (mapping < 0).any() or len(mapping) != model.estimator.n_features_in_:
        raise ValueError("Incomplete transformed-to-original mapping")
    return mapping


def training_background(model, paths, config):
    records = [r for r in model.metadata["split"] if r["split"] == "train"]
    records = sorted(records, key=lambda r: r["sample_id"])
    if config.background_size > len(records):
        raise ValueError("Background size exceeds the training cohort")
    expected = model.metadata.get("source_files", [])[1:]
    if len(expected) != len(model.features) or list(paths) != [
        f.name for f in model.features
    ]:
        raise ValueError("Training source provenance is required for background")
    for path, original in zip(paths.values(), expected):
        if sha256(path) != original["sha256"]:
            raise ValueError("Background rasters differ from fitted training sources")
    with _open_factors(paths, model.features) as sources:
        first = sources[0]
        protocol = model.metadata["spatial_protocol"]
        if (
            first.crs.to_string() != protocol["crs"]
            or list(first.transform)[:6] != protocol["transform"]
            or list(first.shape) != protocol["shape"]
        ):
            raise ValueError("Background grid differs from training grid")
        chosen = np.sort(
            np.random.default_rng(config.seed).choice(
                len(records), config.background_size, replace=False
            )
        )
        selected = [records[i] for i in chosen]
        matrix = np.empty((len(selected), len(sources)))
        for i, record in enumerate(selected):
            window = Window(record["column"], record["row"], 1, 1)
            matrix[i] = _read_matrix(sources, window)[0]
    transformed = model.transform_features(
        {f.name: matrix[:, i] for i, f in enumerate(model.features)}
    )
    return transformed, [r["sample_id"] for r in selected]


def _positive_output(raw, expected_value, classes, n, p):
    classes = np.asarray(classes)
    matches = np.flatnonzero(classes == 1)
    if classes.shape != (2,) or set(classes.tolist()) != {0, 1} or len(matches) != 1:
        raise ValueError("Expected binary classes including positive label 1")
    positive = int(matches[0])
    values = np.stack(raw, axis=-1) if isinstance(raw, list) else np.asarray(raw)
    expected = np.asarray(expected_value)
    if values.shape != (n, p, len(classes)) or expected.shape != (len(classes),):
        raise ValueError("Unsupported TreeExplainer result dimensions")
    return values[:, :, positive], float(expected[positive]), positive


def _additivity(phi, base, score, atol, rtol):
    phi, base, score = (
        np.asarray(phi, dtype=float),
        np.asarray(base, dtype=float),
        np.asarray(score, dtype=float),
    )
    if not all(np.isfinite(a).all() for a in (phi, base, score)):
        raise ValueError("Non-finite SHAP/base/score")
    errors = np.abs(base + phi.sum(axis=1) - score)
    if (errors > atol + rtol * np.abs(score)).any():
        raise ValueError(f"SHAP additivity failed; max error {float(errors.max())}")
    return float(errors.max(initial=0))


@dataclass(frozen=True)
class Explanations:
    values: np.ndarray
    transformed_phi: np.ndarray
    grouped_phi: np.ndarray
    base: np.ndarray
    score: np.ndarray
    max_error: float


class RFExplainer:
    def __init__(self, model_directory, config, background_rasters=None):
        self.model = load_model(model_directory)
        self.config = config
        if not isinstance(self.model.estimator, RandomForestClassifier):
            raise TypeError("Only fitted RandomForestClassifier is supported")
        self.mapping = _mapping(self.model)
        self.model_id = sha256(Path(model_directory) / "model.joblib")
        background, ids = None, []
        if config.feature_perturbation == "interventional":
            if background_rasters is None:
                raise ValueError("Interventional SHAP needs verified training rasters")
            background, ids = training_background(
                self.model, background_rasters, config
            )
        elif background_rasters is not None:
            raise ValueError("Path-dependent mode must not receive external background")
        self.tree = shap.TreeExplainer(
            self.model.estimator,
            data=shap.maskers.Independent(background, max_samples=len(background))
            if background is not None
            else None,
            model_output=config.model_output,
            feature_perturbation=config.feature_perturbation,
            feature_names=self.model.transformed_feature_names,
        )
        if background is not None and not np.array_equal(self.tree.data, background):
            raise ValueError("SHAP changed/subsampled the configured background")
        self.background_ids = ids
        self.background_values = background
        self.formats = set()

    def provenance(self):
        return {
            "model_id": self.model_id,
            "model_cohort_sha256": self.model.metadata["cohort_sha256"],
            "split_id": record_sha256(self.model.metadata["split"]),
            "experiment": self.model.metadata["experiment"],
            "artifact_notice": "SYNTHETIC SOFTWARE TEST"
            if self.model.metadata["experiment"]["data_kind"] == "synthetic_test"
            else "real_inputs_as_declared",
            "config": asdict(self.config),
            "positive_class": 1,
            "class_order": self.model.estimator.classes_.tolist(),
            "score_semantics": "uncalibrated class-1 RF sampling score",
            "output_space": "class_1_rf_score",
            "tree_model_output": self.config.model_output,
            "background_ids": self.background_ids,
            "background_sha256": hashlib.sha256(
                self.background_values.tobytes()
            ).hexdigest()
            if self.background_values is not None
            else None,
            "background_semantics": "sampled verified train points"
            if self.background_ids
            else "training path counts stored in fitted trees; no external background",
            "feature_schema": [asdict(f) for f in self.model.features],
            "transformed_feature_names": self.model.transformed_feature_names,
            "transformed_to_original": self.mapping.tolist(),
            "observed_shap_formats": sorted(self.formats),
            "versions": {
                p: version(p)
                for p in (
                    "shap",
                    "numpy",
                    "scikit-learn",
                    "rasterio",
                    "shapely",
                    "numba",
                )
            },
        }

    def explain(self, values):
        matrix = feature_matrix(values, self.model.features)
        if not len(matrix):
            raise ValueError("No samples to explain")
        encoded, grouped, bases, scores = [], [], [], []
        maximum = 0.0
        for start in range(0, len(matrix), self.config.batch_size):
            batch = matrix[start : start + self.config.batch_size]
            columns = {f.name: batch[:, i] for i, f in enumerate(self.model.features)}
            transformed = self.model.transform_features(columns)
            raw = self.tree.shap_values(
                transformed, check_additivity=False, approximate=False
            )
            phi, base, positive = _positive_output(
                raw,
                self.tree.expected_value,
                self.model.estimator.classes_,
                len(batch),
                len(self.mapping),
            )
            self.formats.add(
                f"{type(raw).__name__}:{np.asarray(raw).shape[1:]}:positive_index={positive}"
            )
            score = self.model.score(columns)
            base = np.full(len(batch), base)
            factors = np.column_stack(
                [
                    phi[:, self.mapping == i].sum(axis=1)
                    for i in range(len(self.model.features))
                ]
            )
            maximum = max(
                maximum,
                _additivity(phi, base, score, self.config.atol, self.config.rtol),
                _additivity(factors, base, score, self.config.atol, self.config.rtol),
            )
            encoded.append(phi)
            grouped.append(factors)
            bases.append(base)
            scores.append(score)
        return Explanations(
            matrix,
            np.concatenate(encoded),
            np.concatenate(grouped),
            np.concatenate(bases),
            np.concatenate(scores),
            maximum,
        )


class _Summary:
    def __init__(self, feature_count):
        self.count = self.total = 0
        self.signed = np.zeros(feature_count)
        self.absolute = np.zeros(feature_count)
        self.values = np.zeros(feature_count)
        self.value_counts = np.zeros(feature_count, dtype=int)
        self.base = self.score = 0.0

    def add(self, values, phi, base, score, total):
        self.total += int(total)
        self.count += len(phi)
        self.signed += phi.sum(axis=0)
        self.absolute += np.abs(phi).sum(axis=0)
        self.values += np.nansum(values, axis=0)
        self.value_counts += np.isfinite(values).sum(axis=0)
        self.base += float(base.sum())
        self.score += float(score.sum())

    def result(self, engine, city_id, zone_id, kind, pixel_area=None):
        importance = self.absolute / self.count if self.count else None
        ranking = np.argsort(-importance, kind="stable") if self.count else []
        ranks = {int(index): rank + 1 for rank, index in enumerate(ranking)}
        denominator = float(self.absolute.sum())
        return {
            "city_id": city_id,
            "zone_id": zone_id,
            "zone_kind": kind,
            "model_id": engine.model_id,
            "aggregation_method": "mean_of_signed_grouped_SHAP_and_mean_absolute_grouped_SHAP",
            "valid_cells": self.count,
            "valid_coverage": self.count / self.total if self.total else None,
            "domain_cells": self.total,
            "valid_area_m2": self.count * pixel_area
            if pixel_area is not None
            else None,
            "nodata_fraction": 1 - self.count / self.total if self.total else None,
            "mean_base_value": self.base / self.count if self.count else None,
            "mean_rf_score": self.score / self.count if self.count else None,
            "features": [
                {
                    "feature_id": f.name,
                    "feature_value": float(self.values[i] / self.value_counts[i])
                    if self.value_counts[i] and getattr(f, "categories", None) is None
                    else None,
                    "feature_value_aggregation": "mean_available_original_values"
                    if getattr(f, "categories", None) is None
                    else "not_aggregated_categorical",
                    "signed_shap_contribution": float(self.signed[i] / self.count)
                    if self.count
                    else None,
                    "importance": float(importance[i]) if self.count else None,
                    "importance_method": "mean_absolute_after_signed_one_hot_grouping",
                    "relative_importance_percent": float(
                        100 * self.absolute[i] / denominator
                    )
                    if denominator
                    else (0.0 if self.count else None),
                    "rank": ranks.get(i),
                }
                for i, f in enumerate(engine.model.features)
            ],
            "provenance": engine.provenance(),
        }


def local_records(engine, explanation, sample_ids, city_id, zone_id):
    if any(
        not isinstance(value, str) or not value.strip()
        for value in (city_id, zone_id, *sample_ids)
    ):
        raise ValueError(
            "Local explanations require non-empty string city/zone/sample IDs"
        )
    if len(sample_ids) != len(explanation.score) or len(set(sample_ids)) != len(
        sample_ids
    ):
        raise ValueError("Supply unique IDs matching explained samples")
    provenance = engine.provenance()
    records = []
    for row, sid in enumerate(sample_ids):
        denominator = np.abs(explanation.grouped_phi[row]).sum()
        for i, feature in enumerate(engine.model.features):
            value, phi = explanation.values[row, i], explanation.grouped_phi[row, i]
            records.append(
                {
                    "sample_id": str(sid),
                    "city_id": city_id,
                    "zone_id": zone_id,
                    "model_id": engine.model_id,
                    "feature_id": feature.name,
                    "feature_value": float(value) if np.isfinite(value) else None,
                    "signed_shap_contribution": float(phi),
                    "importance": float(abs(phi)),
                    "relative_importance_percent": float(100 * abs(phi) / denominator)
                    if denominator
                    else 0.0,
                    "base_value": float(explanation.base[row]),
                    "rf_score": float(explanation.score[row]),
                    "aggregation_method": "local_signed_grouped_SHAP",
                    "valid_coverage": 1.0,
                    "provenance": {
                        "model_id": engine.model_id,
                        "split_id": provenance["split_id"],
                        "experiment": provenance["experiment"],
                        "artifact_notice": provenance["artifact_notice"],
                        "output_space": "class_1_rf_score",
                        "feature_perturbation": engine.config.feature_perturbation,
                        "model_output": engine.config.model_output,
                        "background_ids": engine.background_ids,
                    },
                }
            )
    return records


def _publish(staging, output, metadata, kind):
    staging, output = Path(staging), Path(output)
    _json(staging / "metadata.json", metadata)
    manifest = {
        "format_version": 1,
        "kind": kind,
        "files": {p.name: sha256(p) for p in sorted(staging.iterdir())},
    }
    _json(staging / "manifest.json", manifest)
    _json(
        staging / "COMPLETE.json",
        {"format_version": 1, "manifest_sha256": sha256(staging / "manifest.json")},
    )
    output.mkdir(exist_ok=False)
    for name in [*manifest["files"], "manifest.json", "COMPLETE.json"]:
        os.link(staging / name, output / name)


def verify_bundle(directory, kind=None):
    directory = Path(directory)
    try:
        complete = json.loads((directory / "COMPLETE.json").read_text(encoding="utf-8"))
        if complete["format_version"] != 1 or complete["manifest_sha256"] != sha256(
            directory / "manifest.json"
        ):
            raise ValueError("Invalid completion marker")
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if (
            manifest["format_version"] != 1
            or manifest["kind"] not in {"local", "spatial"}
            or (kind and manifest["kind"] != kind)
        ):
            raise ValueError("Unsupported SHAP bundle")
        for name, checksum in manifest["files"].items():
            if (
                Path(name).name != name
                or (directory / name).is_symlink()
                or sha256(directory / name) != checksum
            ):
                raise ValueError("SHAP artifact checksum/path mismatch")
        if {p.name for p in directory.iterdir()} != set(manifest["files"]) | {
            "manifest.json",
            "COMPLETE.json",
        }:
            raise ValueError("Unexpected or incomplete artifact set")
        return json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("Incomplete or corrupt SHAP artifacts") from error


def save_local(engine, values, sample_ids, directory, *, city_id, zone_id):
    output = Path(directory).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    result = engine.explain(values)
    records = local_records(engine, result, sample_ids, city_id, zone_id)
    summary = _Summary(len(engine.model.features))
    summary.add(
        result.values, result.grouped_phi, result.base, result.score, len(result.score)
    )
    with tempfile.TemporaryDirectory(
        prefix=".shap-local-", dir=output.parent
    ) as temporary:
        staging = Path(temporary)
        np.savez_compressed(
            staging / "explanations.npz",
            values=result.values,
            transformed_phi=result.transformed_phi,
            grouped_phi=result.grouped_phi,
            base=result.base,
            score=result.score,
            sample_ids=np.asarray(sample_ids, dtype=str),
        )
        _json(staging / "local-records.json", records)
        _json(
            staging / "global-summary.json",
            summary.result(engine, city_id, zone_id, "points"),
        )
        _publish(
            staging,
            output,
            {
                **engine.provenance(),
                "kind": "local",
                "city_id": city_id,
                "zone_id": zone_id,
                "sample_count": len(result.score),
                "max_additivity_error": result.max_error,
            },
            "local",
        )
    return result


def load_local(directory):
    metadata = verify_bundle(directory, "local")
    with np.load(Path(directory) / "explanations.npz", allow_pickle=False) as arrays:
        values = {key: arrays[key].copy() for key in arrays.files}
    n, p = metadata["sample_count"], len(metadata["feature_schema"])
    config = SHAPConfig(**metadata["config"])
    mapping = np.asarray(metadata["transformed_to_original"])
    if (
        set(values)
        != {"values", "transformed_phi", "grouped_phi", "base", "score", "sample_ids"}
        or values["values"].shape != (n, p)
        or values["grouped_phi"].shape != (n, p)
        or values["base"].shape != (n,)
        or values["score"].shape != (n,)
        or values["sample_ids"].shape != (n,)
        or len(set(values["sample_ids"].tolist())) != n
        or values["transformed_phi"].shape != (n, len(mapping))
        or mapping.dtype.kind not in "iu"
        or (mapping < 0).any()
        or (mapping >= p).any()
        or np.isinf(values["values"]).any()
    ):
        raise ValueError("Invalid saved local dimensions")
    regrouped = np.column_stack(
        [values["transformed_phi"][:, mapping == i].sum(axis=1) for i in range(p)]
    )
    if not np.allclose(
        regrouped, values["grouped_phi"], atol=config.atol, rtol=config.rtol
    ):
        raise ValueError("Saved signed grouping mismatch")
    _additivity(
        values["transformed_phi"],
        values["base"],
        values["score"],
        config.atol,
        config.rtol,
    )
    _additivity(
        values["grouped_phi"],
        values["base"],
        values["score"],
        metadata["config"]["atol"],
        metadata["config"]["rtol"],
    )
    return metadata, values


def _windows(source, size):
    for row in range(0, source.height, size):
        for col in range(0, source.width, size):
            yield Window(
                col, row, min(size, source.width - col), min(size, source.height - row)
            )


def explain_cells(engine, paths, eligible_mask, pixels):
    pixels = np.asarray(pixels)
    if (
        pixels.ndim != 2
        or pixels.shape[1] != 2
        or pixels.dtype.kind not in "iu"
        or not len(pixels)
    ):
        raise ValueError("Selected pixels must be a non-empty Nx2 integer array")
    with (
        _open_factors(paths, engine.model.features) as sources,
        rasterio.open(eligible_mask) as mask,
    ):
        _metric_grid([*sources, mask])
        if (
            (pixels < 0).any()
            or (pixels[:, 0] >= mask.height).any()
            or (pixels[:, 1] >= mask.width).any()
        ):
            raise ValueError("Selected cell is outside raster")
        rows = []
        for row, col in pixels:
            window = Window(int(col), int(row), 1, 1)
            allowed = mask.read(1, window=window, masked=True)
            if np.ma.getmaskarray(allowed)[0, 0] or allowed.data[0, 0] != 1:
                raise ValueError("Selected cell is excluded by eligibility mask")
            rows.append(_read_matrix(sources, window)[0])
    values = np.array(rows)
    return engine.explain(
        {f.name: values[:, i] for i, f in enumerate(engine.model.features)}
    )


def _zones(zones, crs, grid_crs):
    if CRS.from_user_input(crs) != grid_crs:
        raise ValueError("Zone CRS differs from raster CRS")
    ids, result = set(), []
    for zone in zones:
        if (
            not zone.get("zone_id")
            or zone["zone_id"] in ids
            or not zone.get("city_id")
            or zone.get("kind") not in {"city", "district", "polygon"}
        ):
            raise ValueError("Supply unique zone IDs, city IDs and explicit zone kind")
        geometry = shape(zone["geometry"])
        if (
            geometry.geom_type not in {"Polygon", "MultiPolygon"}
            or not geometry.is_valid
            or not np.isfinite(get_coordinates(geometry)).all()
        ):
            raise ValueError("Invalid polygon zone")
        ids.add(zone["zone_id"])
        result.append((zone, geometry))
    return result


def _validate_spatial_files(directory, metadata):
    directory = Path(directory)
    spatial_config = SpatialConfig(**metadata["spatial_config"])
    if metadata["factor_files"] != [
        f"shap_{i:03}.tif" for i in range(len(metadata["feature_schema"]))
    ]:
        raise ValueError("Output factor file schema mismatch")
    names = [*metadata["factor_files"], "base.tif", "rf_score.tif", "valid.tif"]
    maximum, count = 0.0, 0
    with ExitStack() as stack:
        sources = [
            stack.enter_context(rasterio.open(directory / name)) for name in names
        ]
        _metric_grid(sources)
        for source in sources[:-1]:
            if (
                source.dtypes != (spatial_config.dtype,)
                or source.nodata
                != np.asarray(spatial_config.nodata, dtype=spatial_config.dtype).item()
                or source.tags().get("units") != "class_1_rf_score"
            ):
                raise ValueError("Output dtype/NoData/units differ from metadata")
        reference = sources[0]
        if (
            reference.crs.to_string() != metadata["grid"]["crs"]
            or list(reference.transform)[:6] != metadata["grid"]["transform"]
            or list(reference.shape) != metadata["grid"]["shape"]
        ):
            raise ValueError("Output grid metadata mismatch")
        for window in _windows(reference, metadata["spatial_config"]["window_size"]):
            arrays = [s.read(1, window=window, masked=True) for s in sources[:-1]]
            valid = ~np.ma.getmaskarray(arrays[0])
            if any(not np.array_equal(~np.ma.getmaskarray(a), valid) for a in arrays):
                raise ValueError("Output valid masks differ")
            if not np.array_equal(
                sources[-1].read(1, window=window), valid.astype("uint8")
            ):
                raise ValueError("Saved eligibility differs from SHAP masks")
            phi = np.column_stack([a.data[valid] for a in arrays[:-2]])
            maximum = max(
                maximum,
                _additivity(
                    phi,
                    arrays[-2].data[valid],
                    arrays[-1].data[valid],
                    metadata["config"]["export_atol"],
                    metadata["config"]["rtol"],
                ),
            )
            count += int(valid.sum())
    if count != metadata["valid_cells"]:
        raise ValueError("Valid cell count differs from metadata")
    return maximum


def validate_spatial(directory):
    metadata = verify_bundle(directory, "spatial")
    return {
        "metadata": metadata,
        "max_saved_additivity_error": _validate_spatial_files(directory, metadata),
    }


def explain_rasters(
    engine,
    paths,
    eligible_mask,
    directory,
    spatial_config,
    *,
    city_id,
    run_id="shap-export",
    grid_id=None,
    zones=(),
    zones_crs=None,
):
    if not isinstance(city_id, str) or not city_id.strip():
        raise ValueError("Supply city_id")
    if (
        not isinstance(run_id, str)
        or not run_id.strip()
        or (
            grid_id is not None
            and (not isinstance(grid_id, str) or not grid_id.strip())
        )
    ):
        raise ValueError("Supply nonempty run_id/grid_id")
    output = Path(directory).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    p = len(engine.model.features)
    with (
        _open_factors(paths, engine.model.features) as sources,
        rasterio.open(eligible_mask) as mask,
    ):
        _metric_grid([*sources, mask])
        reference = sources[0]
        geometry_id = grid_sha256(
            reference.crs.to_string(), reference.transform, reference.shape
        )
        zone_specs = _zones(zones, zones_crs, reference.crs) if zones else []
        summaries = [_Summary(p) for _ in range(len(zone_specs) + 1)]
        names = [f"shap_{i:03}.tif" for i in range(p)]
        area = abs(
            reference.transform.a * reference.transform.e
            - reference.transform.b * reference.transform.d
        )
        max_raw = max_cast = max_cast_value = 0.0
        profile = {
            "driver": "GTiff",
            "width": reference.width,
            "height": reference.height,
            "count": 1,
            "crs": reference.crs,
            "transform": reference.transform,
            "dtype": spatial_config.dtype,
            "nodata": spatial_config.nodata,
            "compress": "DEFLATE",
        }
        with tempfile.TemporaryDirectory(
            prefix=".shap-spatial-", dir=output.parent
        ) as temporary:
            staging = Path(temporary)
            with ExitStack() as stack:
                targets = [
                    stack.enter_context(rasterio.open(staging / name, "w", **profile))
                    for name in [*names, "base.tif", "rf_score.tif"]
                ]
                valid_target = stack.enter_context(
                    rasterio.open(
                        staging / "valid.tif",
                        "w",
                        **{**profile, "dtype": "uint8", "nodata": 255},
                    )
                )
                for i, target in enumerate(targets):
                    target.update_tags(
                        units="class_1_rf_score",
                        model_id=engine.model_id,
                        artifact_notice=engine.provenance()["artifact_notice"],
                        feature_id=engine.model.features[i].name
                        if i < p
                        else ("base_value" if i == p else "rf_score"),
                    )
                for window in _windows(reference, spatial_config.window_size):
                    matrix = _read_matrix(sources, window)
                    allowed = mask.read(1, window=window, masked=True)
                    if not np.isin(allowed.compressed(), (0, 1)).all():
                        raise ValueError(
                            "Eligibility mask must contain 0/1 or masked NoData"
                        )
                    domain = (
                        ~np.ma.getmaskarray(allowed) & (allowed.data == 1)
                    ).ravel()
                    finite = np.isfinite(matrix)
                    if (
                        engine.model.missing == "error"
                        and (domain & finite.any(axis=1) & ~finite.all(axis=1)).any()
                    ):
                        raise ValueError(
                            "Missing predictors in eligible cells under error policy"
                        )
                    valid = domain & (
                        finite.any(axis=1)
                        if engine.model.missing == "impute"
                        else finite.all(axis=1)
                    )
                    shape_ = (int(window.height), int(window.width))
                    output_values = np.full(
                        (len(matrix), p + 2),
                        spatial_config.nodata,
                        dtype=spatial_config.dtype,
                    )
                    phi = np.empty((0, p))
                    base = score = np.empty(0)
                    if valid.any():
                        explanation = engine.explain(
                            {
                                f.name: matrix[valid, i]
                                for i, f in enumerate(engine.model.features)
                            }
                        )
                        phi, base, score = (
                            explanation.grouped_phi,
                            explanation.base,
                            explanation.score,
                        )
                        raw = np.column_stack((phi, base, score))
                        cast = raw.astype(spatial_config.dtype)
                        if (
                            not np.isfinite(cast).all()
                            or (
                                cast
                                == np.asarray(
                                    spatial_config.nodata, dtype=spatial_config.dtype
                                )
                            ).any()
                        ):
                            raise ValueError(
                                "NoData collision or unrepresentable SHAP output"
                            )
                        max_raw = max(max_raw, explanation.max_error)
                        max_cast_value = max(
                            max_cast_value, float(np.max(np.abs(raw - cast)))
                        )
                        max_cast = max(
                            max_cast,
                            _additivity(
                                cast[:, :p].astype(float),
                                cast[:, p].astype(float),
                                score,
                                engine.config.export_atol,
                                engine.config.rtol,
                            ),
                        )
                        output_values[valid] = cast
                    summaries[0].add(matrix[valid], phi, base, score, len(matrix))
                    for i, (_, geometry) in enumerate(zone_specs):
                        selected = (
                            np.zeros(len(matrix), dtype=bool)
                            if geometry.is_empty
                            else geometry_mask(
                                [geometry.__geo_interface__],
                                out_shape=shape_,
                                transform=reference.transform
                                @ Affine.translation(window.col_off, window.row_off),
                                invert=True,
                                all_touched=False,
                            ).ravel()
                        )
                        subset = selected[valid]
                        summaries[i + 1].add(
                            matrix[valid][subset],
                            phi[subset],
                            base[subset],
                            score[subset],
                            int(selected.sum()),
                        )
                    for i, target in enumerate(targets):
                        target.write(
                            output_values[:, i].reshape(shape_), 1, window=window
                        )
                    valid_target.write(
                        valid.reshape(shape_).astype("uint8"), 1, window=window
                    )
            metadata = {
                **engine.provenance(),
                "kind": "spatial",
                "city_id": city_id,
                "run_id": run_id,
                "grid_id": grid_id
                if grid_id is not None
                else f"grid-sha256:{geometry_id}",
                "grid_sha256": geometry_id,
                "spatial_config": asdict(spatial_config),
                "factor_files": names,
                "grid": {
                    "crs": reference.crs.to_string(),
                    "transform": list(reference.transform)[:6],
                    "shape": list(reference.shape),
                    "bounds": list(reference.bounds),
                    "pixel_area_m2": area,
                },
                "valid_cells": summaries[0].count,
                "max_additivity_error": max_raw,
                "max_cast_vs_original_score_error": max_cast,
                "max_value_cast_error": max_cast_value,
                "zone_rule": "GDAL polygon rasterization, pixel centre, all_touched=False; clipped to raster footprint; overlapping zones independent",
                "zones": list(zones),
                "zones_crs": str(zones_crs) if zones_crs is not None else None,
                "source_files": [
                    {
                        "feature_id": f.name,
                        "path": str(Path(path).resolve()),
                        "sha256": sha256(path),
                    }
                    for f, path in zip(engine.model.features, paths.values())
                ],
                "eligible_mask": {
                    "path": str(Path(eligible_mask).resolve()),
                    "sha256": sha256(eligible_mask),
                },
            }
            metadata["max_saved_additivity_error"] = _validate_spatial_files(
                staging, metadata
            )
            rows = [summaries[0].result(engine, city_id, city_id, "city_domain", area)]
            rows.extend(
                summary.result(
                    engine, spec["city_id"], spec["zone_id"], spec["kind"], area
                )
                for summary, (spec, _) in zip(summaries[1:], zone_specs)
            )
            _json(staging / "zone-summaries.json", rows)
            _publish(staging, output, metadata, "spatial")
    return metadata


def aggregate_zones(directory, zones, zones_crs, *, city_id):
    metadata = verify_bundle(directory, "spatial")
    _validate_spatial_files(directory, metadata)
    if city_id != metadata["city_id"]:
        raise ValueError("city_id differs from source SHAP bundle")
    directory = Path(directory)
    with ExitStack() as stack:
        sources = [
            stack.enter_context(rasterio.open(directory / name))
            for name in [*metadata["factor_files"], "base.tif", "rf_score.tif"]
        ]
        reference = sources[0]
        specs = _zones(zones, zones_crs, reference.crs)
        summaries = [_Summary(len(metadata["factor_files"])) for _ in specs]
        for window in _windows(reference, metadata["spatial_config"]["window_size"]):
            arrays = [s.read(1, window=window, masked=True) for s in sources]
            valid = ~np.ma.getmaskarray(arrays[0])
            phi = np.column_stack([a.data[valid] for a in arrays[:-2]])
            for summary, (_, geometry) in zip(summaries, specs):
                selected = (
                    np.zeros(valid.shape, dtype=bool)
                    if geometry.is_empty
                    else geometry_mask(
                        [geometry.__geo_interface__],
                        out_shape=valid.shape,
                        transform=reference.transform
                        @ Affine.translation(window.col_off, window.row_off),
                        invert=True,
                        all_touched=False,
                    )
                )
                subset = selected[valid]
                summary.add(
                    np.full((int(subset.sum()), len(metadata["factor_files"])), np.nan),
                    phi[subset],
                    arrays[-2].data[valid][subset],
                    arrays[-1].data[valid][subset],
                    int(selected.sum()),
                )

    def artifact_provenance():
        return {
            "model_id": metadata["model_id"],
            "artifact_manifest_sha256": sha256(directory / "manifest.json"),
            "output_space": metadata["output_space"],
            "experiment": metadata["experiment"],
            "artifact_notice": metadata["artifact_notice"],
            "source_context": {
                key: metadata.get(key)
                for key in ("city_id", "run_id", "grid_id", "grid_sha256", "split_id")
            },
        }

    context = SimpleNamespace(
        model_id=metadata["model_id"],
        model=SimpleNamespace(
            features=[SimpleNamespace(**f) for f in metadata["feature_schema"]]
        ),
        provenance=artifact_provenance,
    )

    return [
        summary.result(
            context,
            spec.get("city_id", city_id),
            spec["zone_id"],
            spec["kind"],
            metadata["grid"]["pixel_area_m2"],
        )
        for summary, (spec, _) in zip(summaries, specs)
    ]


def run_from_config(config_path):
    config_path = Path(config_path).resolve()
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or set(raw) - {
        "model_directory",
        "shap",
        "background_rasters",
        "rasters",
        "eligible_mask",
        "output_directory",
        "spatial",
        "city_id",
        "run_id",
        "grid_id",
        "zones",
        "zones_crs",
    }:
        raise ValueError("Unrecognized SHAP configuration keys")

    def path(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Supply non-empty local paths")
        return (config_path.parent / value).resolve()

    background = (
        {k: path(v) for k, v in raw["background_rasters"].items()}
        if raw.get("background_rasters")
        else None
    )
    engine = RFExplainer(
        path(raw["model_directory"]), SHAPConfig(**raw["shap"]), background
    )
    return explain_rasters(
        engine,
        {k: path(v) for k, v in raw["rasters"].items()},
        path(raw["eligible_mask"]),
        path(raw["output_directory"]),
        SpatialConfig(**raw["spatial"]),
        city_id=raw["city_id"],
        run_id=raw.get("run_id", "shap-export"),
        grid_id=raw.get("grid_id"),
        zones=raw.get("zones", ()),
        zones_crs=raw.get("zones_crs"),
    )


def main():
    parser = argparse.ArgumentParser(description="Task #81 SHAP for a saved fitted RF")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    try:
        metadata = run_from_config(args.config)
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "valid_cells": metadata["valid_cells"],
                "max_additivity_error": metadata["max_saved_additivity_error"],
            }
        )
    )


if __name__ == "__main__":
    main()
