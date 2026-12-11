"""Task #80 regression tests; all inputs and fitted models are synthetic."""

import csv
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import rasterio
import yaml
from rasterio.crs import CRS
from rasterio.transform import Affine
from sklearn.impute import SimpleImputer

from src.model.baselines import (
    BaselineConfig,
    FactorConfig,
    RasterLayer,
    SpatialSplit,
    run_baselines,
)
from src.model.random_forest import (
    Feature,
    RFConfig,
    feature_matrix,
    freeze_split,
    load_model,
    load_split,
    prepare_samples,
    run_from_config,
    save_model,
    save_split,
    spatial_groups,
    train_random_forest,
)

EXPERIMENT = {"data_kind": "synthetic_test", "scope": "test_fixture"}


@pytest.fixture
def inputs():
    features = (Feature("test_signal", "test_unit"), Feature("test_aux", "test_unit"))
    transform = Affine(30, 0, 400000, 0, -30, 5700000)
    layers = {
        "test_signal": RasterLayer(
            np.ma.array(np.tile([1.0, 2.0, 1.0, 2.0], (12, 1))),
            CRS.from_epsg(32642),
            transform,
            -9999,
        ),
        "test_aux": RasterLayer(
            np.ma.array(np.arange(48, dtype=float).reshape(12, 4)),
            CRS.from_epsg(32642),
            transform,
            -9999,
        ),
    }
    pixels = np.array([(r, c) for r in range(12) for c in range(4)])
    xs, ys = rasterio.transform.xy(transform, pixels[:, 0], pixels[:, 1])
    kwargs = {
        "layers": layers,
        "features": features,
        "ids": np.array([f"test-{i}" for i in range(48)]),
        "labels": np.tile([0, 1, 0, 1], 12),
        "xs": xs,
        "ys": ys,
        "point_crs": "EPSG:32642",
        "groups": np.repeat([f"block-{i:02}" for i in range(12)], 4),
        "missing": "impute",
    }
    config = RFConfig(
        seed=17,
        cv_splits=3,
        param_grid={"n_estimators": [12], "max_depth": [2, None]},
        scoring="roc_auc",
        missing="impute",
    )
    return kwargs, config


def columns(data, indices=None):
    values = data.values if indices is None else data.values[indices]
    return {f.name: values[:, i] for i, f in enumerate(data.features)}


def test_training_reproducibility_spatial_cv_and_ids(inputs):
    kwargs, config = inputs
    data = prepare_samples(**kwargs)
    result = train_random_forest(data, config, experiment=EXPERIMENT)
    again = train_random_forest(data, config, result.split, experiment=EXPERIMENT)
    np.testing.assert_array_equal(
        result.model.score(columns(data)), again.model.score(columns(data))
    )
    np.testing.assert_array_equal(result.model.predict(columns(data)), data.labels)
    assert result.model.metadata == again.model.metadata
    assert not result.split.test_indices.flags.writeable
    assert not set(data.groups[result.split.train_indices]) & set(
        data.groups[result.split.test_indices]
    )
    validation_ids = []
    for fold in result.model.metadata["cv"]:
        assert not set(fold["train_ids"]) & set(fold["validation_ids"])
        assert not set(fold["train_groups"]) & set(fold["validation_groups"])
        assert not set(data.ids[result.split.test_indices]) & set(
            fold["train_ids"] + fold["validation_ids"]
        )
        validation_ids.extend(fold["validation_ids"])
    assert sorted(validation_ids) == sorted(data.ids[result.split.train_indices])
    assert result.model.metadata["positive_class"] == 1
    assert result.model.metadata["holdout_evaluation"] == "reserved_for_TG23"
    assert len(result.model.metadata["cv_results"]) == 2
    json.dumps(result.model.metadata, allow_nan=False)


def test_holdout_cannot_influence_preprocessing_hpo_or_fit(inputs, monkeypatch):
    kwargs, config = inputs
    data = prepare_samples(**kwargs)
    split = freeze_split(data, config)
    matrix = data.values.copy()
    matrix[split.train_indices[0], 0] = np.nan
    data = replace(data, values=matrix)
    original = train_random_forest(data, config, split, experiment=EXPERIMENT)
    changed_values, changed_labels = matrix.copy(), data.labels.copy()
    changed_values[split.test_indices] = 1e9
    changed_labels[split.test_indices] = 1 - changed_labels[split.test_indices]
    seen = []
    actual_fit = SimpleImputer.fit

    def record_fit(self, values, y=None):
        seen.append(np.array(values, copy=True))
        return actual_fit(self, values, y)

    monkeypatch.setattr(SimpleImputer, "fit", record_fit)
    changed = train_random_forest(
        replace(data, values=changed_values, labels=changed_labels),
        config,
        split,
        experiment=EXPERIMENT,
    )
    assert seen and all(np.nanmax(v) < 1e9 for v in seen)
    expected_sizes = [len(a) for a, _ in original.folds] * 4 + [
        len(split.train_indices)
    ] * 2
    assert sorted(len(v) for v in seen) == sorted(expected_sizes)
    for i in range(2):
        imputer = (
            changed.model.pipeline.named_steps["preprocess"]
            .named_transformers_[f"feature_{i}"]
            .named_steps["imputer"]
        )
        assert imputer.statistics_[0] == pytest.approx(
            np.nanmedian(matrix[split.train_indices, i])
        )
    np.testing.assert_array_equal(
        original.model.score(columns(data)), changed.model.score(columns(data))
    )
    assert (
        original.model.metadata["best_params"] == changed.model.metadata["best_params"]
    )
    assert original.model.metadata["cv_results"] == changed.model.metadata["cv_results"]
    np.testing.assert_array_equal(split.test_indices, changed.split.test_indices)


@pytest.mark.parametrize("bad", ["2", "0.5", "flood", "nan", "None"])
def test_invalid_labels(inputs, bad):
    kwargs, _ = inputs
    labels = kwargs["labels"].astype("U20")
    labels[0] = bad
    with pytest.raises(ValueError, match="label"):
        prepare_samples(**{**kwargs, "labels": labels})


def test_unknown_nodata_outside_and_missing_exclusions(inputs):
    kwargs, _ = inputs
    labels = kwargs["labels"].astype("U20")
    labels[:3] = ["unknown", "255", "-9999"]
    xs = np.array(kwargs["xs"])
    xs[3] = 0
    layers = dict(kwargs["layers"])
    layers["test_signal"] = replace(
        layers["test_signal"], data=layers["test_signal"].data.copy()
    )
    layers["test_signal"].data[1, 0] = -9999
    layers["test_signal"].data[1, 1] = np.ma.masked
    data = prepare_samples(
        **{**kwargs, "labels": labels, "xs": xs, "layers": layers, "missing": "drop"}
    )
    assert data.source_rows.tolist() == list(range(6, 48))
    assert [r["reason"] for r in data.excluded] == [
        "unknown_or_nodata_label",
        "unknown_or_nodata_label",
        "unknown_or_nodata_label",
        "outside_raster",
        "missing_predictor",
        "missing_predictor",
    ]
    imputed = prepare_samples(**{**kwargs, "layers": layers})
    assert len(imputed.ids) == 48 and np.isnan(imputed.values).sum() == 2
    with pytest.raises(ValueError, match="Missing predictor"):
        prepare_samples(**{**kwargs, "layers": layers, "missing": "error"})
    for layer in layers.values():
        layer.data[1, 0] = np.ma.masked
    excluded = prepare_samples(**{**kwargs, "layers": layers})
    assert excluded.excluded[0]["reason"] == "all_predictors_nodata"


@pytest.mark.parametrize(
    "case", ["crs", "shape", "transform", "resolution", "geographic", "singular"]
)
def test_grid_and_crs_validation(inputs, case):
    kwargs, _ = inputs
    layers = dict(kwargs["layers"])
    layer = layers["test_aux"]
    if case == "crs":
        layer = replace(layer, crs=CRS.from_epsg(32639))
    elif case == "shape":
        layer = replace(layer, data=np.ones((2, 2)))
    elif case == "transform":
        layer = replace(layer, transform=Affine.translation(1, 0) @ layer.transform)
    elif case == "resolution":
        layer = replace(layer, transform=Affine(60, 0, 400000, 0, -60, 5700000))
    elif case == "singular":
        layer = replace(layer, transform=Affine(0, 0, 0, 0, 0, 0))
    else:
        layers = {k: replace(v, crs=CRS.from_epsg(4326)) for k, v in layers.items()}
        layer = layers["test_aux"]
    layers["test_aux"] = layer
    with pytest.raises(ValueError):
        prepare_samples(**{**kwargs, "layers": layers})


def test_feature_schema_and_nonnumeric_inputs(inputs):
    kwargs, config = inputs
    data = prepare_samples(**kwargs)
    model = train_random_forest(data, config, experiment=EXPERIMENT).model
    for values in (
        {"test_aux": data.values[:, 1], "test_signal": data.values[:, 0]},
        {"test_signal": data.values[:, 0]},
        {"test_signal": ["bad"] * 48, "test_aux": data.values[:, 1]},
        {"test_signal": np.full(48, np.inf), "test_aux": data.values[:, 1]},
        {"test_signal": np.full(48, np.nan), "test_aux": np.full(48, np.nan)},
    ):
        with pytest.raises(ValueError):
            model.score(values)
    with pytest.raises(ValueError, match="unique"):
        feature_matrix({"a": [1.0]}, (Feature("a", "m"), Feature("a", "m")))
    with pytest.raises(ValueError):
        prepare_samples(
            **{**kwargs, "layers": dict(reversed(list(kwargs["layers"].items())))}
        )


def test_categorical_features_and_shap_handoff(inputs):
    kwargs, config = inputs
    features = (Feature("test_signal", "category", (1.0, 2.0)), kwargs["features"][1])
    data = prepare_samples(**{**kwargs, "features": features})
    model = train_random_forest(data, config, experiment=EXPERIMENT).model
    transformed = model.transform_features(columns(data))
    assert transformed.shape == (48, 3)
    assert len(model.transformed_feature_names) == 3
    np.testing.assert_array_equal(
        model.estimator.predict(transformed), model.predict(columns(data))
    )
    bad = columns(data)
    bad["test_signal"] = np.full(48, 99.0)
    with pytest.raises(ValueError, match="category"):
        model.score(bad)


def test_insufficient_groups_single_class_and_cv_failure(inputs):
    kwargs, config = inputs
    with pytest.raises(ValueError, match="spatial blocks"):
        train_random_forest(
            prepare_samples(**{**kwargs, "groups": np.repeat("a", 48)}),
            config,
            experiment=EXPERIMENT,
        )
    with pytest.raises(ValueError, match="both binary classes"):
        train_random_forest(
            prepare_samples(**{**kwargs, "labels": np.zeros(48, dtype=int)}),
            config,
            experiment=EXPERIMENT,
        )
    data = prepare_samples(**kwargs)
    with pytest.raises(ValueError, match="training spatial groups"):
        train_random_forest(data, replace(config, cv_splits=20), experiment=EXPERIMENT)
    impossible = replace(
        data,
        groups=np.repeat(["a", "b", "c", "d"], 12),
        labels=np.repeat([0, 1, 0, 1], 12),
    )
    split = SpatialSplit(np.arange(24), np.arange(24, 48))
    with pytest.raises(ValueError, match="both classes"):
        train_random_forest(
            impossible, replace(config, cv_splits=2), split, experiment=EXPERIMENT
        )
    values = data.values.copy()
    split = freeze_split(data, config)
    values[split.train_indices, 0] = np.nan
    with pytest.raises(ValueError, match="entirely missing"):
        train_random_forest(
            replace(data, values=values), config, split, experiment=EXPERIMENT
        )


def test_split_overlap_and_shared_baseline_contract(inputs, tmp_path):
    kwargs, config = inputs
    data = prepare_samples(**kwargs)
    result = train_random_forest(data, config, experiment=EXPERIMENT)
    save_split(tmp_path / "split.csv", data, result.split)
    loaded = load_split(tmp_path / "split.csv", data)
    np.testing.assert_array_equal(loaded.test_indices, result.split.test_indices)
    reordered = replace(
        data,
        ids=data.ids[::-1],
        labels=data.labels[::-1],
        groups=data.groups[::-1],
        values=data.values[::-1],
        pixels=data.pixels[::-1],
        source_rows=data.source_rows[::-1],
        coordinates=data.coordinates[::-1],
    )
    mapped = load_split(tmp_path / "split.csv", reordered)
    assert set(reordered.ids[mapped.test_indices]) == set(
        data.ids[result.split.test_indices]
    )
    with pytest.raises(FileExistsError):
        save_split(tmp_path / "split.csv", data, result.split)
    with pytest.raises(ValueError, match="cohort"):
        load_split(
            tmp_path / "split.csv",
            replace(data, ids=np.array([f"new-{i}" for i in range(48)])),
        )
    with pytest.raises(ValueError, match="cohort"):
        load_split(
            tmp_path / "split.csv",
            replace(data, provenance={**data.provenance, "crs": "EPSG:32639"}),
        )
    baseline = run_baselines(
        {"test_signal": kwargs["layers"]["test_signal"]},
        data.baseline_samples(),
        BaselineConfig({"test_signal": FactorConfig((1, 2), (1, 5))}, np.ones((1, 1))),
        split=result.split,
    )
    assert baseline.split is result.split
    with pytest.raises(ValueError, match="overlap"):
        freeze_split(
            data, config, SpatialSplit(np.arange(0, 48, 2), np.arange(1, 48, 2))
        )


def test_blocks_coordinates_ids_and_cell_conflicts(inputs):
    kwargs, _ = inputs
    groups = spatial_groups(
        [0, 99, 100, -1], [0, 99, 0, 0], "EPSG:32642", 100, [0, 0], "test"
    )
    assert groups.tolist() == ["test:0:0", "test:0:0", "test:1:0", "test:-1:0"]
    generated = prepare_samples(
        **{**kwargs, "groups": None},
        block_size_m=30,
        origin=[400000, 5700000],
        namespace="synthetic",
    )
    assert generated.provenance["block_size_m"] == 30
    for patch in (
        {"ids": np.repeat("duplicate", 48)},
        {"xs": np.full(48, np.nan)},
        {"point_crs": "invalid"},
    ):
        with pytest.raises((ValueError, rasterio.errors.CRSError)):
            prepare_samples(**{**kwargs, **patch})
    xs, ys, groups = list(kwargs["xs"]), list(kwargs["ys"]), kwargs["groups"].copy()
    xs[4], ys[4] = xs[0], ys[0]
    with pytest.raises(ValueError, match="different spatial groups"):
        prepare_samples(**{**kwargs, "xs": xs, "ys": ys})
    with pytest.raises(ValueError, match="metres"):
        spatial_groups([0], [0], "EPSG:4326", 10, [0, 0], "test")


@pytest.mark.parametrize(
    "patch",
    [
        {"seed": None},
        {"cv_splits": 1},
        {"missing": "native"},
        {"param_grid": {"random_state": [99]}},
        {"param_grid": {}},
        {"scoring": "test_auc"},
        {"test_fraction": 1},
    ],
)
def test_invalid_configuration(inputs, patch):
    _, config = inputs
    with pytest.raises(ValueError):
        replace(config, **patch)


def test_model_roundtrip_metadata_and_corruption(inputs, tmp_path):
    kwargs, config = inputs
    data = prepare_samples(**kwargs)
    model = train_random_forest(data, config, experiment=EXPERIMENT).model
    save_model(model, tmp_path / "model")
    restored = load_model(tmp_path / "model")
    np.testing.assert_array_equal(
        model.score(columns(data)), restored.score(columns(data))
    )
    np.testing.assert_array_equal(
        model.predict(columns(data)), restored.predict(columns(data))
    )
    meta_path = tmp_path / "model/metadata.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    assert metadata["feature_schema"][0]["name"] == "test_signal"
    assert metadata["experiment"] == EXPERIMENT
    assert len(metadata["split"]) == 48 and len(metadata["cv"]) == 3
    assert len(metadata["model_sha256"]) == len(metadata["cohort_sha256"]) == 64
    with pytest.raises(FileExistsError):
        save_model(model, tmp_path / "model")
    metadata["versions"]["scikit-learn"] = "0.0"
    meta_path.write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(ValueError, match="versions"):
        load_model(tmp_path / "model")
    with (tmp_path / "model/model.joblib").open("ab") as file:
        file.write(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        load_model(tmp_path / "model")


def test_configured_separation_rejects_without_changing_holdout(inputs):
    kwargs, config = inputs
    data = prepare_samples(**kwargs)
    split = freeze_split(data, config)
    original_test = split.test_indices.copy()
    with pytest.raises(ValueError, match="min_separation_m"):
        train_random_forest(
            data, replace(config, min_separation_m=60), split, experiment=EXPERIMENT
        )
    np.testing.assert_array_equal(split.test_indices, original_test)
    result = train_random_forest(
        data, replace(config, min_separation_m=10), split, experiment=EXPERIMENT
    )
    assert result.model.metadata["config"]["min_separation_m"] == 10
    selected = np.r_[np.arange(32), np.arange(44, 48)]
    spaced = replace(
        data,
        **{
            name: getattr(data, name)[selected]
            for name in (
                "values",
                "labels",
                "ids",
                "groups",
                "pixels",
                "source_rows",
                "coordinates",
            )
        },
    )
    spaced_split = SpatialSplit(np.arange(32), np.arange(32, 36))
    freeze_split(spaced, replace(config, min_separation_m=60), spaced_split)
    with pytest.raises(ValueError, match="min_separation_m"):
        train_random_forest(
            spaced,
            replace(config, min_separation_m=60),
            spaced_split,
            experiment=EXPERIMENT,
        )
    with pytest.raises(ValueError, match="min_separation_m"):
        replace(config, min_separation_m=-1)


def write_synthetic_config(directory, kwargs, config):
    for name, layer in kwargs["layers"].items():
        with rasterio.open(
            directory / f"{name}.tif",
            "w",
            driver="GTiff",
            height=12,
            width=4,
            count=1,
            dtype="float64",
            crs=layer.crs,
            transform=layer.transform,
            nodata=-9999,
        ) as file:
            file.write(layer.data.filled(-9999), 1)
    with (directory / "points.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["id", "label", "x", "y", "group"])
        writer.writerows(
            zip(
                kwargs["ids"],
                kwargs["labels"],
                kwargs["xs"],
                kwargs["ys"],
                kwargs["groups"],
            )
        )
    raw = {
        "experiment": EXPERIMENT,
        "features": [
            {"name": f.name, "unit": f.unit, "path": f"{f.name}.tif"}
            for f in kwargs["features"]
        ],
        "training": {
            "seed": config.seed,
            "cv_splits": config.cv_splits,
            "missing": config.missing,
            "scoring": config.scoring,
            "param_grid": dict(config.param_grid),
        },
        "inventory": {
            "points": "points.csv",
            "crs": kwargs["point_crs"],
            "excluded_labels": ["255", "unknown", "-9999", ""],
            "columns": {
                "id": "id",
                "label": "label",
                "x": "x",
                "y": "y",
                "group": "group",
            },
        },
        "output_directory": "artifacts",
    }
    (directory / "config.yaml").write_text(
        yaml.safe_dump(raw, sort_keys=False), encoding="utf-8"
    )
    return directory / "config.yaml"


def test_file_pipeline_cli_and_reload(inputs, tmp_path):
    kwargs, config = inputs
    path = write_synthetic_config(tmp_path, kwargs, config)
    process = subprocess.run(
        [sys.executable, "-m", "src.model.random_forest", "--config", str(path)],
        cwd=Path(__file__).resolve().parents[2],
        check=False,
        text=True,
        capture_output=True,
    )
    assert process.returncode == 0, process.stderr
    model = load_model(tmp_path / "artifacts")
    data = prepare_samples(**kwargs)
    np.testing.assert_array_equal(model.predict(columns(data)), data.labels)
    assert len(model.metadata["source_files"]) == 3
    assert model.metadata["configuration_yaml"] == path.read_text(encoding="utf-8")
    assert (tmp_path / "artifacts/cohort.csv").exists()
    with pytest.raises(FileExistsError):
        run_from_config(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["shared_split"] = "artifacts/split.csv"
    raw["output_directory"] = "shared_artifacts"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    second = run_from_config(path)
    assert model.metadata["split"] == second.model.metadata["split"]


def test_interrupted_cli_is_not_a_standalone_model(inputs, tmp_path, monkeypatch):
    from src.model import random_forest as module

    kwargs, config = inputs
    path = write_synthetic_config(tmp_path, kwargs, config)

    def interrupted(*args, **kwargs):
        raise OSError("interrupted after model metadata")

    monkeypatch.setattr(module, "save_split", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        run_from_config(path)
    with pytest.raises(ValueError, match="Incomplete|completion"):
        load_model(tmp_path / "artifacts")


def test_dataset_api_cannot_bypass_cell_group_validation(inputs):
    kwargs, config = inputs
    data = prepare_samples(**kwargs)
    pixels = data.pixels.copy()
    coordinates = data.coordinates.copy()
    pixels[4], coordinates[4] = pixels[0], coordinates[0]
    with pytest.raises(ValueError, match="cell.*groups"):
        freeze_split(replace(data, pixels=pixels, coordinates=coordinates), config)


@pytest.mark.parametrize(
    "missing", ["split.csv", "cohort.csv", "manifest.json", "COMPLETE.json"]
)
def test_training_bundle_requires_every_export(inputs, tmp_path, missing):
    kwargs, config = inputs
    run_from_config(write_synthetic_config(tmp_path, kwargs, config))
    assert load_model(tmp_path / "artifacts", require_training_bundle=True)
    (tmp_path / "artifacts" / missing).unlink()
    with pytest.raises(ValueError, match="Incomplete|completion"):
        load_model(tmp_path / "artifacts")


@pytest.mark.parametrize("export", ["split.csv", "cohort.csv"])
def test_export_cannot_disagree_with_embedded_cohort(inputs, tmp_path, export):
    from src.model.random_forest import _complete_training_bundle

    kwargs, config = inputs
    run_from_config(write_synthetic_config(tmp_path, kwargs, config))
    bundle = tmp_path / "artifacts"
    path = bundle / export
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("sample-00", "different-id"), encoding="utf-8")
    # Ensure mutation regardless of fixture ID spelling.
    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    rows[0]["sample_id"] = "different-id"
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (bundle / "COMPLETE.json").unlink()
    _complete_training_bundle(bundle)
    with pytest.raises(ValueError, match="export differs"):
        load_model(bundle)


def test_standalone_and_legacy_are_not_full_training_bundles(inputs, tmp_path):
    kwargs, config = inputs
    model = train_random_forest(
        prepare_samples(**kwargs), config, experiment=EXPERIMENT
    ).model
    save_model(model, tmp_path / "standalone")
    assert load_model(tmp_path / "standalone")
    with pytest.raises(ValueError, match="standalone/legacy"):
        load_model(tmp_path / "standalone", require_training_bundle=True)
