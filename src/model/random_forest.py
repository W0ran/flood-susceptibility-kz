"""TG-22 RF kernel with a frozen outer split and training-only spatial CV."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
import rasterio
import yaml
from rasterio.crs import CRS
from rasterio.warp import transform as transform_coordinates
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold
from sklearn.neighbors import NearestNeighbors
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from src.model.baselines import (
    PointSamples,
    SpatialSplit,
    SplitConfig,
    check_raster_grids,
    read_raster,
    spatial_block_split,
    validate_split,
)


def _file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def record_sha256(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def grid_sha256(crs, transform, shape):
    return record_sha256(
        {"crs": crs, "transform": list(transform)[:6], "shape": list(shape)}
    )


@dataclass(frozen=True)
class Feature:
    name: str
    unit: str
    categories: tuple[float, ...] | None = None


@dataclass(frozen=True)
class RFConfig:
    seed: int
    cv_splits: int
    param_grid: Mapping[str, list]
    scoring: str
    missing: str
    test_fraction: float = 0.3
    max_split_states: int = 100000
    min_separation_m: float = 0.0

    def __post_init__(self):
        if (
            type(self.seed) is not int
            or not 0 <= self.seed < 2**32
            or type(self.cv_splits) is not int
            or self.cv_splits < 2
        ):
            raise ValueError("Supply an integer seed and cv_splits >= 2")
        if self.missing not in {"error", "drop", "impute"}:
            raise ValueError("missing must be error, drop or impute")
        if self.scoring not in {"roc_auc", "f1", "accuracy", "balanced_accuracy"}:
            raise ValueError("Unsupported training CV scoring")
        allowed = {
            "n_estimators",
            "max_depth",
            "max_features",
            "min_samples_split",
            "min_samples_leaf",
            "max_leaf_nodes",
            "class_weight",
            "bootstrap",
            "criterion",
            "max_samples",
            "min_impurity_decrease",
            "ccp_alpha",
        }
        if not isinstance(self.param_grid, Mapping) or not self.param_grid:
            raise ValueError("Supply a non-empty RF param_grid")
        if any(
            key not in allowed or not isinstance(values, list) or not values
            for key, values in self.param_grid.items()
        ):
            raise ValueError(
                "param_grid must contain supported RF parameters and lists"
            )
        if not np.isfinite(self.test_fraction) or not 0 < self.test_fraction < 1:
            raise ValueError("test_fraction must be between zero and one")
        if type(self.max_split_states) is not int or self.max_split_states < 1:
            raise ValueError("max_split_states must be positive")
        if not np.isfinite(self.min_separation_m) or self.min_separation_m < 0:
            raise ValueError("min_separation_m must be finite and non-negative")


def validate_schema(features):
    features = tuple(features)
    names = [f.name for f in features]
    if not features or len(set(names)) != len(names):
        raise ValueError("Feature schema requires unique names")
    for feature in features:
        if not isinstance(feature.name, str) or not feature.name.strip():
            raise ValueError("Feature names must be non-empty strings")
        if not isinstance(feature.unit, str) or not feature.unit.strip():
            raise ValueError(
                "Declare a unit for every feature (use 'category' if needed)"
            )
        if feature.categories is not None:
            cats = np.asarray(feature.categories)
            if (
                cats.ndim != 1
                or not len(cats)
                or cats.dtype.kind not in "iuf"
                or not np.isfinite(cats).all()
                or not (np.diff(cats) > 0).all()
            ):
                raise ValueError(
                    "Categories must be finite, numeric, sorted and unique"
                )
    return features


def feature_matrix(values, features):
    features = validate_schema(features)
    if not isinstance(values, Mapping) or list(values) != [f.name for f in features]:
        raise ValueError("Feature names and order must match the saved schema")
    columns = []
    for feature in features:
        source = np.ma.asarray(values[feature.name])
        if source.ndim != 1 or source.dtype.kind not in "iuf":
            raise ValueError("Features must be one-dimensional numeric arrays")
        column = source.astype(float).filled(np.nan)
        if np.isinf(column).any():
            raise ValueError("Infinite feature values are invalid")
        if (
            feature.categories is not None
            and not np.isin(column[np.isfinite(column)], feature.categories).all()
        ):
            raise ValueError(f"Undeclared category in {feature.name}")
        columns.append(column)
    if len({len(c) for c in columns}) != 1:
        raise ValueError("Feature columns must have equal lengths")
    return np.column_stack(columns)


@dataclass(frozen=True)
class Dataset:
    features: tuple[Feature, ...]
    values: np.ndarray
    labels: np.ndarray
    ids: np.ndarray
    groups: np.ndarray
    pixels: np.ndarray
    source_rows: np.ndarray
    coordinates: np.ndarray
    excluded: tuple[dict, ...]
    provenance: dict

    def baseline_samples(self):
        return PointSamples(self.pixels.copy(), self.labels.copy(), self.groups.copy())


def _metric_crs(crs):
    crs = CRS.from_user_input(crs)
    if not crs.is_projected or crs.linear_units.lower() not in {"metre", "meter"}:
        raise ValueError("Spatial blocks require a projected CRS in metres")
    return crs


def spatial_groups(xs, ys, crs, block_size_m, origin, namespace):
    _metric_crs(crs)
    xy = np.column_stack((xs, ys)).astype(float)
    origin = np.asarray(origin, dtype=float)
    if (
        xy.ndim != 2
        or xy.shape[1] != 2
        or not np.isfinite(xy).all()
        or origin.shape != (2,)
        or not np.isfinite(origin).all()
        or not np.isfinite(block_size_m)
        or block_size_m <= 0
        or not isinstance(namespace, str)
        or not namespace.strip()
    ):
        raise ValueError("Supply finite coordinates, block size, origin and namespace")
    blocks = np.floor((xy - origin) / block_size_m)
    return np.array([f"{namespace}:{int(x)}:{int(y)}" for x, y in blocks])


def prepare_samples(
    layers,
    features,
    ids,
    labels,
    xs,
    ys,
    point_crs,
    *,
    missing,
    groups=None,
    block_size_m=None,
    origin=None,
    namespace=None,
    excluded_labels=("unknown", "255", "-9999", ""),
):
    features = validate_schema(features)
    if list(layers) != [f.name for f in features]:
        raise ValueError("Raster feature names and order must match schema")
    reference = check_raster_grids(layers.values())
    _metric_crs(reference.crs)
    if missing not in {"error", "drop", "impute"}:
        raise ValueError("Invalid missing policy")
    ids, labels = np.asarray(ids), np.asarray(labels)
    if (
        ids.ndim != 1
        or labels.shape != ids.shape
        or not len(ids)
        or any(not isinstance(i, str) or not i.strip() for i in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("Supply unique sample IDs and one label per sample")
    if np.shape(xs) != ids.shape or np.shape(ys) != ids.shape:
        raise ValueError("Coordinates must match sample IDs")
    xy = np.column_stack((xs, ys)).astype(float)
    if not np.isfinite(xy).all():
        raise ValueError("Coordinates must be finite")
    tx, ty = transform_coordinates(point_crs, reference.crs, xy[:, 0], xy[:, 1])
    if not np.isfinite(np.column_stack((tx, ty))).all():
        raise ValueError("Coordinate transformation produced invalid coordinates")
    rr, cc = rasterio.transform.rowcol(reference.transform, tx, ty)
    pixels = np.column_stack((rr, cc)).astype(np.int64)
    if groups is None:
        if block_size_m is None or origin is None:
            raise ValueError("Supply groups or explicit block size and origin")
        groups = spatial_groups(tx, ty, reference.crs, block_size_m, origin, namespace)
    elif block_size_m is not None:
        raise ValueError("Choose supplied groups or generated blocks")
    groups = np.asarray(groups)
    if groups.shape != ids.shape or any(
        not isinstance(g, str) or not g.strip() for g in groups
    ):
        raise ValueError("Every sample requires a non-empty spatial group")
    excluded_tokens = {str(label).strip() for label in excluded_labels}
    if excluded_tokens & {"0", "1"}:
        raise ValueError("Binary labels cannot be excluded")
    tokens = [str(label).strip() for label in labels]
    excluded, keep = [], np.ones(len(ids), dtype=bool)
    numeric_labels = np.zeros(len(ids), dtype=np.int64)
    inside = (
        (pixels >= 0).all(axis=1)
        & (pixels[:, 0] < reference.data.shape[0])
        & (pixels[:, 1] < reference.data.shape[1])
    )
    values = np.full((len(ids), len(features)), np.nan)
    for j, feature in enumerate(features):
        layer = layers[feature.name]
        if layer.data.dtype.kind not in "iuf":
            raise ValueError("Raster factors must be numeric")
        selected = np.flatnonzero(inside)
        p = pixels[selected]
        valid = layer.valid[p[:, 0], p[:, 1]]
        selected, p = selected[valid], p[valid]
        values[selected, j] = layer.data.data[p[:, 0], p[:, 1]]
    for i, token in enumerate(tokens):
        reason = None
        if token in excluded_tokens:
            reason = "unknown_or_nodata_label"
        elif token not in {"0", "1"}:
            raise ValueError(f"Invalid flood/non-flood label for sample {ids[i]}")
        else:
            numeric_labels[i] = int(token)
            if not inside[i]:
                reason = "outside_raster"
            elif np.isnan(values[i]).all():
                reason = "all_predictors_nodata"
            elif np.isnan(values[i]).any() and missing == "drop":
                reason = "missing_predictor"
            elif np.isnan(values[i]).any() and missing == "error":
                raise ValueError(f"Missing predictor for sample {ids[i]}")
        if reason:
            keep[i] = False
            excluded.append(
                {
                    "sample_id": str(ids[i]),
                    "source_row": i,
                    "reason": reason,
                    "label": token,
                    "group": str(groups[i]),
                }
            )
    matrix = feature_matrix(
        {f.name: values[keep, j] for j, f in enumerate(features)}, features
    )
    pixel_groups = {}
    pixel_labels = {}
    for pixel, group, label in zip(pixels[keep], groups[keep], numeric_labels[keep]):
        key = tuple(pixel)
        if key in pixel_groups and pixel_groups[key] != group:
            raise ValueError("The same raster cell belongs to different spatial groups")
        if key in pixel_labels and pixel_labels[key] != label:
            raise ValueError("Conflicting labels in the same raster cell")
        pixel_groups[key], pixel_labels[key] = group, label
    if not keep.any():
        raise ValueError("No eligible samples after exclusion")
    return Dataset(
        features,
        matrix,
        numeric_labels[keep],
        ids[keep].copy(),
        groups[keep].copy(),
        pixels[keep].copy(),
        np.flatnonzero(keep),
        np.column_stack((tx, ty))[keep].copy(),
        tuple(excluded),
        {
            "crs": reference.crs.to_string(),
            "transform": list(reference.transform)[:6],
            "shape": list(reference.data.shape),
            "point_crs": CRS.from_user_input(point_crs).to_string(),
            "group_method": "supplied"
            if block_size_m is None
            else "metric_square_blocks",
            "block_size_m": block_size_m,
            "origin": list(origin) if origin is not None else None,
            "namespace": namespace,
            "missing": missing,
            "excluded_labels": sorted(excluded_tokens),
        },
    )


def _validate_dataset(data, config):
    if (
        data.values.ndim != 2
        or data.values.shape[1] != len(data.features)
        or data.labels.shape != (len(data.values),)
        or data.groups.shape != data.labels.shape
        or data.pixels.shape != (len(data.values), 2)
        or data.source_rows.shape != data.labels.shape
        or data.coordinates.shape != (len(data.values), 2)
        or not np.isfinite(data.coordinates).all()
    ):
        raise ValueError("Dataset dimensions mismatch")
    matrix = feature_matrix(
        {f.name: data.values[:, j] for j, f in enumerate(data.features)}, data.features
    )
    if matrix.shape != data.values.shape or data.values.shape[0] != len(data.labels):
        raise ValueError("Dataset dimensions mismatch")
    if len(set(data.ids)) != len(data.ids) or len(data.ids) != len(matrix):
        raise ValueError("Dataset IDs must be unique and match rows")
    if set(data.labels.tolist()) != {0, 1}:
        raise ValueError("Training requires both binary classes")
    if data.provenance.get("missing") != config.missing:
        raise ValueError("Preparation and training missing policies must match")
    if config.missing != "impute" and not np.isfinite(matrix).all():
        raise ValueError("Missing predictors require impute or cohort preparation")
    if (
        data.ids.shape != data.labels.shape
        or any(
            not isinstance(v, str) or not v.strip() for v in [*data.ids, *data.groups]
        )
        or data.pixels.dtype.kind not in "iu"
        or (data.pixels < 0).any()
        or np.isnan(matrix).all(axis=1).any()
    ):
        raise ValueError("Invalid Dataset IDs/groups/pixels or all-missing row")
    cells = {}
    for pixel, group, label in zip(data.pixels, data.groups, data.labels):
        key = tuple(pixel)
        if key in cells and cells[key][0] != group:
            raise ValueError("The same raster cell belongs to different spatial groups")
        if key in cells and cells[key][1] != label:
            raise ValueError("Conflicting labels in the same raster cell")
        cells[key] = (group, label)


def freeze_split(data, config, split=None):
    _validate_dataset(data, config)
    if split is None:
        split = spatial_block_split(
            data.groups,
            data.labels,
            SplitConfig(config.test_fraction, config.seed, config.max_split_states),
        )
    validate_split(split, data.groups, data.labels)
    _check_separation(data.coordinates, split.train_indices, split.test_indices, config)
    train, test = split.train_indices.copy(), split.test_indices.copy()
    train.setflags(write=False)
    test.setflags(write=False)
    return SpatialSplit(train, test)


def _check_separation(coordinates, train, validation, config):
    if config.min_separation_m:
        distances, _ = (
            NearestNeighbors(n_neighbors=1, algorithm="kd_tree")
            .fit(coordinates[train])
            .kneighbors(coordinates[validation])
        )
        if float(distances.min()) < config.min_separation_m:
            raise ValueError(
                "Spatial partitions violate min_separation_m; split unchanged"
            )


def split_records(data, split):
    validate_split(split, data.groups, data.labels)
    train = set(split.train_indices.tolist())
    return [
        {
            "sample_id": str(sid),
            "source_row": int(row),
            "block_id": str(group),
            "label": int(label),
            "split": "train" if i in train else "test",
            "row": int(data.pixels[i, 0]),
            "column": int(data.pixels[i, 1]),
            "projected_x": float(data.coordinates[i, 0]),
            "projected_y": float(data.coordinates[i, 1]),
            "crs": data.provenance["crs"],
        }
        for i, (sid, row, group, label) in enumerate(
            zip(data.ids, data.source_rows, data.groups, data.labels)
        )
    ]


def save_split(path, data, split):
    records = split_records(data, split)
    with Path(path).open("x", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def load_split(path, data):
    with Path(path).open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    if len(rows) != len(data.ids) or len({r["sample_id"] for r in rows}) != len(rows):
        raise ValueError("Shared split must contain every eligible ID exactly once")
    lookup = {r["sample_id"]: r for r in rows}
    train, test = [], []
    for i, (sid, group, label) in enumerate(zip(data.ids, data.groups, data.labels)):
        row = lookup.get(sid)
        if (
            row is None
            or row["block_id"] != group
            or int(row["label"]) != label
            or row["split"] not in {"train", "test"}
            or int(row["row"]) != data.pixels[i, 0]
            or int(row["column"]) != data.pixels[i, 1]
            or float(row["projected_x"]) != data.coordinates[i, 0]
            or float(row["projected_y"]) != data.coordinates[i, 1]
            or row["crs"] != data.provenance["crs"]
        ):
            raise ValueError(
                "Shared split IDs, labels, groups or locations differ from cohort"
            )
        (train if row["split"] == "train" else test).append(i)
    split = SpatialSplit(np.array(train, dtype=int), np.array(test, dtype=int))
    validate_split(split, data.groups, data.labels)
    return split


def spatial_cv(data, split, config):
    train = split.train_indices
    labels, groups = data.labels[train], data.groups[train]
    if len(np.unique(groups)) < config.cv_splits:
        raise ValueError("Not enough training spatial groups for CV")
    splitter = StratifiedGroupKFold(
        n_splits=config.cv_splits, shuffle=True, random_state=config.seed
    )
    folds = []
    for fitting, validation in splitter.split(data.values[train], labels, groups):
        validate_split(SpatialSplit(fitting, validation), groups, labels)
        _check_separation(data.coordinates, train[fitting], train[validation], config)
        if np.isnan(data.values[train[fitting]]).all(axis=0).any():
            raise ValueError("A CV training fold has an entirely missing feature")
        folds.append((fitting, validation))
    return tuple(folds)


def _pipeline(features, config):
    transformers = []
    for i, feature in enumerate(features):
        steps = []
        if config.missing == "impute":
            steps.append(
                (
                    "imputer",
                    SimpleImputer(
                        strategy="median"
                        if feature.categories is None
                        else "most_frequent"
                    ),
                )
            )
        if feature.categories is not None:
            steps.append(
                (
                    "encode",
                    OneHotEncoder(
                        categories=[list(feature.categories)],
                        sparse_output=False,
                        handle_unknown="error",
                    ),
                )
            )
        transformer = Pipeline(steps) if steps else "passthrough"
        transformers.append((f"feature_{i}", transformer, [i]))
    return Pipeline(
        [
            ("preprocess", ColumnTransformer(transformers, remainder="drop")),
            ("rf", RandomForestClassifier(random_state=config.seed, n_jobs=1)),
        ]
    )


@dataclass
class RFModel:
    pipeline: Pipeline
    features: tuple[Feature, ...]
    missing: str
    metadata: dict

    def transform_features(self, values):
        matrix = feature_matrix(values, self.features)
        if np.isnan(matrix).all(axis=1).any():
            raise ValueError("Cannot infer samples with all predictors missing")
        if self.missing != "impute" and not np.isfinite(matrix).all():
            raise ValueError("Missing predictors at inference")
        return self.pipeline.named_steps["preprocess"].transform(matrix)

    @property
    def estimator(self):
        return self.pipeline.named_steps["rf"]

    @property
    def transformed_feature_names(self):
        return (
            self.pipeline.named_steps["preprocess"]
            .get_feature_names_out([f.name for f in self.features])
            .tolist()
        )

    def predict(self, values):
        return self.estimator.predict(self.transform_features(values))

    def score(self, values):
        positive = list(self.estimator.classes_).index(1)
        return self.estimator.predict_proba(self.transform_features(values))[
            :, positive
        ]


@dataclass(frozen=True)
class RFResult:
    model: RFModel
    split: SpatialSplit
    folds: tuple


def train_random_forest(data, config, split=None, *, experiment):
    if (
        not isinstance(experiment, Mapping)
        or not experiment.get("data_kind") in {"synthetic_test", "real"}
        or not experiment.get("scope")
    ):
        raise ValueError("Declare experiment data_kind and model scope")
    split = freeze_split(data, config, split)
    folds = spatial_cv(data, split, config)
    train = split.train_indices
    if np.isnan(data.values[train]).all(axis=0).any():
        raise ValueError("A training feature is entirely missing")
    search = GridSearchCV(
        _pipeline(data.features, config),
        {f"rf__{k}": v for k, v in config.param_grid.items()},
        cv=folds,
        scoring=config.scoring,
        refit=True,
        n_jobs=1,
        error_score="raise",
        return_train_score=False,
    )
    search.fit(data.values[train], data.labels[train])
    metadata = {
        "format_version": 1,
        "algorithm": "RandomForestClassifier",
        "score_semantics": "class-1 RF score in the sampling scheme; uncalibrated",
        "positive_class": 1,
        "class_rule": "sklearn predict; argmax, ties select class 0",
        "experiment": dict(experiment),
        "config": asdict(config),
        "feature_schema": [asdict(f) for f in data.features],
        "spatial_protocol": data.provenance,
        "excluded_samples": list(data.excluded),
        "split": split_records(data, split),
        "actual_test_fraction": len(split.test_indices) / len(data.labels),
        "cv": [
            {
                "train_ids": data.ids[train[a]].tolist(),
                "validation_ids": data.ids[train[b]].tolist(),
                "train_groups": sorted(set(data.groups[train[a]])),
                "validation_groups": sorted(set(data.groups[train[b]])),
            }
            for a, b in folds
        ],
        "best_params": search.best_params_,
        "best_cv_score": float(search.best_score_),
        "cv_results": [
            {
                "params": params,
                "mean_score": float(mean),
                "std_score": float(std),
                "fold_scores": [
                    float(search.cv_results_[f"split{i}_test_score"][j])
                    for i in range(config.cv_splits)
                ],
            }
            for j, (params, mean, std) in enumerate(
                zip(
                    search.cv_results_["params"],
                    search.cv_results_["mean_test_score"],
                    search.cv_results_["std_test_score"],
                )
            )
        ],
        "versions": {
            name: version(name)
            for name in ("numpy", "scikit-learn", "rasterio", "joblib", "PyYAML")
        },
        "python": platform.python_version(),
        "holdout_evaluation": "reserved_for_TG23",
    }
    digest = hashlib.sha256()
    digest.update(data.values.astype("<f8").tobytes())
    digest.update(json.dumps(metadata["split"], sort_keys=True).encode())
    metadata["cohort_sha256"] = digest.hexdigest()
    metadata["split_id"] = record_sha256(metadata["split"])
    model = RFModel(search.best_estimator_, data.features, config.missing, metadata)
    metadata["transformed_feature_names"] = model.transformed_feature_names
    metadata["fitted_rf_params"] = model.estimator.get_params()
    return RFResult(model, split, folds)


def save_model(model, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    payload = directory / "model.joblib"
    joblib.dump(model, payload, compress=3)
    metadata = dict(model.metadata)
    metadata["model_sha256"] = _file_sha256(payload)
    (directory / "metadata.json").write_text(
        json.dumps(metadata, indent=2, allow_nan=False), encoding="utf-8"
    )


def _complete_training_bundle(directory):
    directory = Path(directory)
    manifest = {
        "format_version": 1,
        "kind": "rf_training",
        "files": {
            name: _file_sha256(directory / name)
            for name in ("model.joblib", "metadata.json", "split.csv", "cohort.csv")
        },
    }
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    # Completion is published last and without overwriting an existing marker.
    with tempfile.TemporaryDirectory(
        prefix=".rf-complete-", dir=directory.parent
    ) as temporary:
        marker = Path(temporary) / "COMPLETE.json"
        marker.write_text(
            json.dumps(
                {
                    "format_version": 1,
                    "manifest_sha256": _file_sha256(directory / "manifest.json"),
                }
            ),
            encoding="utf-8",
        )
        os.link(marker, directory / marker.name)


def _verify_training_bundle(directory, metadata):
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        marker = json.loads((directory / "COMPLETE.json").read_text(encoding="utf-8"))
        names = {"model.joblib", "metadata.json", "split.csv", "cohort.csv"}
        if (
            manifest["format_version"] != 1
            or manifest["kind"] != "rf_training"
            or marker["format_version"] != 1
            or marker["manifest_sha256"] != _file_sha256(directory / "manifest.json")
            or set(manifest["files"]) != names
            or {p.name for p in directory.iterdir()}
            != names | {"manifest.json", "COMPLETE.json"}
        ):
            raise ValueError("RF training bundle completion/file set mismatch")
        for name, checksum in manifest["files"].items():
            if (directory / name).is_symlink() or _file_sha256(
                directory / name
            ) != checksum:
                raise ValueError("RF training bundle checksum mismatch")
        with (directory / "split.csv").open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
        if rows != [{k: str(v) for k, v in r.items()} for r in metadata["split"]]:
            raise ValueError("RF split export differs from embedded split")
        with (directory / "cohort.csv").open(encoding="utf-8", newline="") as file:
            cohort = list(csv.DictReader(file))
        fields = ("sample_id", "row", "column", "label", "block_id")
        if cohort != [{k: str(r[k]) for k in fields} for r in metadata["split"]]:
            raise ValueError("RF cohort export differs from embedded split")
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("Incomplete or corrupt RF training bundle") from error


def load_model(directory, *, require_training_bundle=False):
    """Load trusted local joblib artifacts only; deserialization executes code."""
    directory = Path(directory)
    metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    if metadata.get("artifact_kind") == "rf_training":
        _verify_training_bundle(directory, metadata)
    elif require_training_bundle:
        raise ValueError(
            "A completed RF training bundle is required; standalone/legacy model supplied"
        )
    payload = directory / "model.joblib"
    if metadata.get("format_version") != 1:
        raise ValueError("Unsupported RF artifact version")
    if _file_sha256(payload) != metadata["model_sha256"]:
        raise ValueError("Model checksum mismatch")
    if any(version(name) != value for name, value in metadata["versions"].items()):
        raise ValueError(
            "Model dependency versions differ; use the recorded environment"
        )
    model = joblib.load(payload)
    if not isinstance(model, RFModel) or json.loads(json.dumps(model.metadata)) != {
        k: v for k, v in metadata.items() if k != "model_sha256"
    }:
        raise ValueError("Model metadata mismatch")
    validate_schema(model.features)
    return model


def run_from_config(config_path):
    config_path = Path(config_path).resolve()
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    allowed = {
        "training",
        "features",
        "inventory",
        "experiment",
        "blocks",
        "shared_split",
        "output_directory",
        "context",
    }
    if not isinstance(raw, dict) or set(raw) - allowed:
        raise ValueError("Invalid or unrecognized training configuration keys")
    config = RFConfig(**raw["training"])
    features = tuple(
        Feature(
            name=f["name"],
            unit=f["unit"],
            categories=tuple(f["categories"])
            if f.get("categories") is not None
            else None,
        )
        for f in raw["features"]
    )
    base = config_path.parent

    def path(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Supply a non-empty local path")
        return (base / value).resolve()

    output = path(raw["output_directory"])
    if output.exists():
        raise FileExistsError(
            "Output directory already exists; no products overwritten"
        )
    layers = {f["name"]: read_raster(path(f["path"])) for f in raw["features"]}
    inventory = raw["inventory"]
    points_path = path(inventory["points"])
    with points_path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    columns = inventory["columns"]
    groups = [row[columns["group"]] for row in rows] if columns.get("group") else None
    data = prepare_samples(
        layers,
        features,
        [row[columns["id"]] for row in rows],
        [row[columns["label"]] for row in rows],
        [float(row[columns["x"]]) for row in rows],
        [float(row[columns["y"]]) for row in rows],
        inventory["crs"],
        missing=config.missing,
        groups=groups,
        excluded_labels=inventory["excluded_labels"],
        **raw.get("blocks", {}),
    )
    split = (
        load_split(path(raw["shared_split"]), data) if raw.get("shared_split") else None
    )
    result = train_random_forest(data, config, split, experiment=raw["experiment"])
    result.model.metadata["configuration_yaml"] = config_path.read_text(
        encoding="utf-8"
    )
    result.model.metadata["source_files"] = [
        {"path": str(p), "sha256": _file_sha256(p)}
        for p in [points_path, *[path(f["path"]) for f in raw["features"]]]
    ]
    result.model.metadata["artifact_kind"] = "rf_training"
    if "context" in raw:
        context = raw["context"]
        if (
            not isinstance(context, dict)
            or set(context) != {"city_id", "run_id", "grid_id"}
            or any(not isinstance(v, str) or not v.strip() for v in context.values())
        ):
            raise ValueError("Training context requires city_id, run_id and grid_id")
        result.model.metadata["training_context"] = dict(context)
    save_model(result.model, output)
    save_split(output / "split.csv", data, result.split)
    with (output / "cohort.csv").open("x", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["sample_id", "row", "column", "label", "block_id"])
        writer.writerows(
            (sid, *pixel, int(label), group)
            for sid, pixel, label, group in zip(
                data.ids, data.pixels, data.labels, data.groups
            )
        )
    _complete_training_bundle(output)
    return result


def main():
    parser = argparse.ArgumentParser(description="TG-22 RF spatial training (Task #80)")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run_from_config(args.config)
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "training_cv_score": result.model.metadata["best_cv_score"],
                "holdout": "reserved_for_TG23",
            }
        )
    )


if __name__ == "__main__":
    from src.model.random_forest import main as entrypoint

    entrypoint()
