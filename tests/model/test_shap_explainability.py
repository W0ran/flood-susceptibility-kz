"""SHAP software tests on synthetic RF models and polygon/raster fixtures only."""

import json
from dataclasses import replace
from pathlib import Path

import joblib
import numpy as np
import pytest
import rasterio
import yaml
from rasterio.transform import Affine
from shapely.geometry import box, mapping
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import OneHotEncoder
from test_random_forest import inputs, write_synthetic_config

from src.model.random_forest import run_from_config as train_fixture
from src.model.shap_explainability import (
    Explanations,
    RFExplainer,
    SHAPConfig,
    SpatialConfig,
    _positive_output,
    _Summary,
    aggregate_zones,
    explain_cells,
    explain_rasters,
    load_local,
    local_records,
    run_from_config,
    save_local,
    sha256,
    validate_spatial,
    verify_bundle,
)


def config(mode="tree_path_dependent", output="raw", batch=7):
    return SHAPConfig(
        mode,
        output,
        "none" if mode == "tree_path_dependent" else "seeded_train_sample",
        0 if mode == "tree_path_dependent" else 12,
        17,
        batch,
        1e-6,
        1e-7,
        1e-6,
    )


def make_fixture(root, categorical=False):
    root.mkdir()
    kwargs, rf_config = inputs.__wrapped__()
    path = write_synthetic_config(root, kwargs, rf_config)
    if categorical:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["features"][0]["categories"] = [1.0, 2.0]
        raw["features"][0]["unit"] = "category"
        path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    train_fixture(path)
    paths = {f.name: root / f"{f.name}.tif" for f in kwargs["features"]}
    return root, paths, kwargs


@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    return make_fixture(tmp_path_factory.mktemp("shap-fixture") / "numeric")


def batch_values(fitted):
    _, paths, _ = fitted
    result = {}
    for name, path in paths.items():
        with rasterio.open(path) as source:
            result[name] = source.read(1).ravel()
    return result


def mask_file(path, reference, values=None):
    with rasterio.open(reference) as source:
        profile = {**source.profile, "dtype": "uint8", "nodata": 255}
        values = np.ones(source.shape, dtype="uint8") if values is None else values
    with rasterio.open(path, "w", **profile) as target:
        target.write(values.astype("uint8"), 1)
    return path


def zones():
    return [
        {
            "zone_id": "test-city",
            "city_id": "test-city",
            "kind": "city",
            "geometry": mapping(box(400000, 5699640, 400120, 5700000)),
        },
        {
            "zone_id": "test-north",
            "city_id": "test-city",
            "kind": "district",
            "geometry": mapping(box(400000, 5699820, 400120, 5700000)),
        },
        {
            "zone_id": "test-outside",
            "city_id": "test-city",
            "kind": "polygon",
            "geometry": mapping(box(0, 0, 10, 10)),
        },
        {
            "zone_id": "test-empty",
            "city_id": "test-city",
            "kind": "polygon",
            "geometry": {"type": "Polygon", "coordinates": []},
        },
    ]


def test_reaggregated_synthetic_zones_keep_data_kind(fitted, tmp_path):
    root, paths, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    mask = mask_file(tmp_path / "mask.tif", paths["test_signal"])
    explain_rasters(
        engine,
        paths,
        mask,
        tmp_path / "spatial",
        SpatialConfig(3, "float32", -9999),
        city_id="test-city",
    )
    rows = aggregate_zones(
        tmp_path / "spatial", zones(), "EPSG:32642", city_id="test-city"
    )
    assert rows[0]["provenance"]["experiment"]["data_kind"] == "synthetic_test"
    assert rows[0]["provenance"]["artifact_notice"] == "SYNTHETIC SOFTWARE TEST"


@pytest.mark.parametrize(
    "mode,output",
    [
        ("tree_path_dependent", "raw"),
        ("interventional", "raw"),
        ("interventional", "probability"),
    ],
)
def test_treeexplainer_class1_additivity_background_and_repeatability(
    fitted, mode, output
):
    root, paths, _ = fitted
    engine = RFExplainer(
        root / "artifacts",
        config(mode, output),
        paths if mode == "interventional" else None,
    )
    result = engine.explain(batch_values(fitted))
    np.testing.assert_allclose(
        result.base + result.grouped_phi.sum(axis=1),
        engine.model.score(batch_values(fitted)),
        atol=1e-6,
    )
    assert result.max_error <= 1e-6
    np.testing.assert_array_equal(
        result.grouped_phi, engine.explain(batch_values(fitted)).grouped_phi
    )
    other = RFExplainer(
        root / "artifacts",
        config(mode, output, batch=48),
        paths if mode == "interventional" else None,
    )
    np.testing.assert_allclose(
        result.grouped_phi, other.explain(batch_values(fitted)).grouped_phi, atol=1e-12
    )
    assert engine.provenance()["output_space"] == "class_1_rf_score"
    assert any(
        "ndarray" in value for value in engine.provenance()["observed_shap_formats"]
    )
    if mode == "interventional":
        train_ids = {
            r["sample_id"]
            for r in engine.model.metadata["split"]
            if r["split"] == "train"
        }
        test_ids = {
            r["sample_id"]
            for r in engine.model.metadata["split"]
            if r["split"] == "test"
        }
        assert len(engine.background_ids) == 12
        assert set(engine.background_ids) <= train_ids
        assert not set(engine.background_ids) & test_ids
        np.testing.assert_array_equal(engine.background_values, other.background_values)
    else:
        assert engine.background_ids == [] and engine.background_values is None


def test_selected_cell_explanations_and_mask(fitted, tmp_path):
    root, paths, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    mask = mask_file(tmp_path / "cells-mask.tif", paths["test_signal"])
    cells = explain_cells(engine, paths, mask, np.array([[0, 0], [1, 2]]))
    full = engine.explain(batch_values(fitted))
    np.testing.assert_allclose(cells.grouped_phi, full.grouped_phi[[0, 6]])
    mask_file(mask, paths["test_signal"], np.zeros((12, 4), dtype="uint8"))
    with pytest.raises(ValueError, match="excluded"):
        explain_cells(engine, paths, mask, np.array([[0, 0]]))
    with pytest.raises(ValueError, match="outside"):
        explain_cells(engine, paths, mask, np.array([[12, 0]]))


def test_positive_class_index_and_shapes_are_checked():
    raw = np.arange(24).reshape(3, 4, 2)
    phi, base, positive = _positive_output(raw, [0.2, 0.8], [1, 0], 3, 4)
    assert base == 0.2 and positive == 0
    np.testing.assert_array_equal(phi, raw[:, :, 0])
    np.testing.assert_array_equal(
        _positive_output([raw[:, :, 0], raw[:, :, 1]], [0.2, 0.8], [0, 1], 3, 4)[0],
        raw[:, :, 1],
    )
    with pytest.raises(ValueError, match="dimensions"):
        _positive_output(raw[:, :, 0], [0.2, 0.8], [0, 1], 3, 4)
    with pytest.raises(ValueError, match="binary"):
        _positive_output(raw, [0.2, 0.8], [0, 2], 3, 4)


def test_no_rf_or_preprocessor_refit(fitted, monkeypatch):
    root, paths, _ = fitted

    def forbidden(*args, **kwargs):
        raise AssertionError("SHAP must never fit RF or preprocessing")

    before = sha256(root / "artifacts/model.joblib")
    for cls in (RandomForestClassifier, SimpleImputer, OneHotEncoder):
        monkeypatch.setattr(cls, "fit", forbidden)
    engine = RFExplainer(
        root / "artifacts", config("interventional", "probability"), paths
    )
    fitted_hash = joblib.hash(engine.model.pipeline)
    engine.explain(batch_values(fitted))
    assert fitted_hash == joblib.hash(engine.model.pipeline)
    assert before == sha256(root / "artifacts/model.joblib")


def test_background_rejects_changed_sources_or_insufficient_train(fitted, tmp_path):
    root, paths, _ = fitted
    with pytest.raises(ValueError, match="training cohort"):
        RFExplainer(
            root / "artifacts",
            replace(config("interventional"), background_size=100),
            paths,
        )
    with pytest.raises(ValueError, match="verified training rasters"):
        RFExplainer(root / "artifacts", config("interventional"))
    changed = dict(paths)
    changed["test_signal"] = tmp_path / "changed.tif"
    changed["test_signal"].write_bytes(paths["test_signal"].read_bytes() + b"changed")
    with pytest.raises(ValueError, match="training sources"):
        RFExplainer(root / "artifacts", config("interventional"), changed)


def test_one_hot_signed_grouping_and_global_absolute_importance(tmp_path):
    fitted = make_fixture(tmp_path / "categorical", categorical=True)
    root, _, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    result = engine.explain(batch_values(fitted))
    assert engine.mapping.tolist() == [0, 0, 1]
    assert result.transformed_phi.shape == (48, 3)
    np.testing.assert_allclose(
        result.grouped_phi[:, 0], result.transformed_phi[:, :2].sum(axis=1)
    )
    np.testing.assert_allclose(
        result.base + result.grouped_phi.sum(axis=1), result.score, atol=1e-12
    )
    summary = _Summary(2)
    signed_grouped = np.array([[0.1, -0.1], [-0.1, 0.1]])
    summary.add(np.zeros((2, 2)), signed_grouped, np.full(2, 0.5), np.full(2, 0.5), 2)
    rows = summary.result(engine, "test", "test", "points")["features"]
    assert rows[0]["signed_shap_contribution"] == 0
    assert rows[0]["importance"] == pytest.approx(0.1)
    assert rows[0]["relative_importance_percent"] == pytest.approx(50)
    assert [r["feature_id"] for r in rows] == ["test_signal", "test_aux"]


def test_schema_missing_and_additivity_failure(fitted):
    root, _, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    values = batch_values(fitted)
    with pytest.raises(ValueError, match="order"):
        engine.explain(dict(reversed(list(values.items()))))
    with pytest.raises(ValueError, match="schema"):
        engine.explain({"test_signal": values["test_signal"]})
    partial = {key: val.copy() for key, val in values.items()}
    partial["test_signal"][0] = np.nan
    assert np.isfinite(engine.explain(partial).grouped_phi).all()
    partial["test_aux"][0] = np.nan
    with pytest.raises(ValueError, match="all predictors"):
        engine.explain(partial)
    engine.tree.expected_value = engine.tree.expected_value + 1
    with pytest.raises(ValueError, match="additivity"):
        engine.explain(values)


def test_local_persistence_contract_zero_contributions_and_corruption(fitted, tmp_path):
    root, _, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    values = batch_values(fitted)
    result = save_local(
        engine,
        values,
        [f"local-{i}" for i in range(48)],
        tmp_path / "local",
        city_id="test",
        zone_id="points",
    )
    metadata, arrays = load_local(tmp_path / "local")
    np.testing.assert_array_equal(result.grouped_phi, arrays["grouped_phi"])
    assert metadata["model_id"] == sha256(root / "artifacts/model.joblib")
    records = json.loads(
        (tmp_path / "local/local-records.json").read_text(encoding="utf-8")
    )
    assert records[0]["provenance"]["experiment"]["data_kind"] == "synthetic_test"
    assert records[0]["provenance"]["artifact_notice"] == "SYNTHETIC SOFTWARE TEST"
    assert {
        "city_id",
        "zone_id",
        "model_id",
        "feature_id",
        "feature_value",
        "signed_shap_contribution",
        "importance",
        "base_value",
        "rf_score",
        "aggregation_method",
        "valid_coverage",
        "provenance",
    } <= records[0].keys()
    zero = Explanations(
        np.zeros((1, 2)),
        np.zeros((1, 2)),
        np.zeros((1, 2)),
        np.array([0.5]),
        np.array([0.5]),
        0.0,
    )
    assert all(
        r["relative_importance_percent"] == 0
        for r in local_records(engine, zero, ["zero"], "test", "test")
    )
    with pytest.raises(FileExistsError):
        save_local(
            engine,
            values,
            list(range(48)),
            tmp_path / "local",
            city_id="test",
            zone_id="test",
        )
    (tmp_path / "local/explanations.npz").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        load_local(tmp_path / "local")


@pytest.mark.parametrize("dtype", ["float32", "float64"])
def test_spatial_windowed_equals_full_and_saved_additivity_zones(
    fitted, tmp_path, dtype
):
    root, paths, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    mask = mask_file(tmp_path / "mask.tif", paths["test_signal"])
    full = engine.explain(batch_values(fitted))
    directory = tmp_path / "spatial"
    metadata = explain_rasters(
        engine,
        paths,
        mask,
        directory,
        SpatialConfig(3, dtype, -9999),
        city_id="test-city",
        zones=zones(),
        zones_crs="EPSG:32642",
    )
    checked = validate_spatial(directory)
    assert checked["max_saved_additivity_error"] <= 1e-6
    assert metadata["valid_cells"] == 48
    assert metadata["grid"]["pixel_area_m2"] == 900
    with rasterio.open(paths["test_signal"]) as reference:
        for i, filename in enumerate(metadata["factor_files"]):
            with rasterio.open(directory / filename) as source:
                assert (
                    source.crs == reference.crs
                    and source.transform == reference.transform
                )
                assert (
                    source.shape == reference.shape
                    and source.bounds == reference.bounds
                )
                assert (
                    source.nodata == -9999
                    and source.tags()["units"] == "class_1_rf_score"
                )
                np.testing.assert_allclose(
                    source.read(1).ravel(), full.grouped_phi[:, i], atol=1e-7
                )
    rows = json.loads((directory / "zone-summaries.json").read_text(encoding="utf-8"))
    assert rows[1]["valid_cells"] == 48 and rows[1]["valid_area_m2"] == 43200
    assert rows[2]["valid_cells"] == 24 and rows[2]["valid_area_m2"] == 21600
    assert rows[3]["valid_cells"] == rows[4]["valid_cells"] == 0
    assert (
        rows[3]["nodata_fraction"] is None
        and rows[3]["features"][0]["importance"] is None
    )
    reaggregated = aggregate_zones(
        directory, zones(), "EPSG:32642", city_id="test-city"
    )
    for before, after in zip(rows[1:], reaggregated):
        assert before["valid_cells"] == after["valid_cells"]
        for a, b in zip(before["features"], after["features"]):
            if a["importance"] is not None:
                assert a["importance"] == pytest.approx(b["importance"], abs=1e-7)
    with pytest.raises(ValueError, match="CRS"):
        aggregate_zones(directory, zones(), "EPSG:4326", city_id="test-city")


@pytest.mark.parametrize(
    "policy,expected", [("impute", 46), ("drop", 45), ("error", None)]
)
def test_spatial_nodata_and_missing_policies(fitted, tmp_path, policy, expected):
    root, paths, _ = fitted
    changed = {}
    for i, (name, path) in enumerate(paths.items()):
        changed[name] = tmp_path / f"{name}.tif"
        with rasterio.open(path) as source:
            data, profile = source.read(1), source.profile
        data[0, 0] = -9999
        if i == 0:
            data[0, 1] = -9999
        with rasterio.open(changed[name], "w", **profile) as target:
            target.write(data, 1)
    eligibility = np.ones((12, 4), dtype="uint8")
    eligibility[0, 2] = 255
    mask = mask_file(tmp_path / "mask.tif", paths["test_signal"], eligibility)
    engine = RFExplainer(root / "artifacts", config())
    engine.model.missing = policy
    if policy == "error":
        with pytest.raises(ValueError, match="Missing predictors"):
            explain_rasters(
                engine,
                changed,
                mask,
                tmp_path / "result",
                SpatialConfig(2, "float32", -9999),
                city_id="test",
            )
        assert not (tmp_path / "result").exists()
        return
    metadata = explain_rasters(
        engine,
        changed,
        mask,
        tmp_path / "result",
        SpatialConfig(2, "float32", -9999),
        city_id="test",
    )
    assert metadata["valid_cells"] == expected
    with rasterio.open(tmp_path / "result/shap_000.tif") as source:
        saved = source.read(1, masked=True)
        assert saved.mask[0, 0] and saved.mask[0, 2]
        assert saved.data[0, 0] == -9999
    validate_spatial(tmp_path / "result")


def test_grid_schema_polygon_mask_and_nodata_collision_fail_safely(fitted, tmp_path):
    root, paths, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    mask = mask_file(tmp_path / "mask.tif", paths["test_signal"])
    with pytest.raises(ValueError, match="order"):
        explain_rasters(
            engine,
            dict(reversed(list(paths.items()))),
            mask,
            tmp_path / "bad-order",
            SpatialConfig(3, "float32", -9999),
            city_id="test",
        )
    with rasterio.open(paths["test_aux"]) as source:
        profile, data = source.profile, source.read(1)
    with rasterio.open(
        tmp_path / "shifted.tif",
        "w",
        **{**profile, "transform": Affine.translation(1, 0) @ profile["transform"]},
    ) as target:
        target.write(data, 1)
    with pytest.raises(ValueError, match="transform"):
        explain_rasters(
            engine,
            {**paths, "test_aux": tmp_path / "shifted.tif"},
            mask,
            tmp_path / "bad-grid",
            SpatialConfig(3, "float32", -9999),
            city_id="test",
        )
    mask_file(mask, paths["test_signal"], np.full((12, 4), 2, dtype="uint8"))
    with pytest.raises(ValueError, match="mask"):
        explain_rasters(
            engine,
            paths,
            mask,
            tmp_path / "bad-mask",
            SpatialConfig(3, "float32", -9999),
            city_id="test",
        )
    mask_file(mask, paths["test_signal"])
    colliding_nodata = float(np.float32(engine.model.score(batch_values(fitted))[0]))
    with pytest.raises(ValueError, match="collision"):
        explain_rasters(
            engine,
            paths,
            mask,
            tmp_path / "bad-nodata",
            SpatialConfig(3, "float32", colliding_nodata),
            city_id="test",
        )
    invalid = [
        {
            **zones()[0],
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]],
            },
        }
    ]
    with pytest.raises(ValueError, match="polygon"):
        explain_rasters(
            engine,
            paths,
            mask,
            tmp_path / "bad-polygon",
            SpatialConfig(3, "float32", -9999),
            city_id="test",
            zones=invalid,
            zones_crs="EPSG:32642",
        )


def test_partial_publication_and_corrupt_rasters_are_rejected(
    fitted, tmp_path, monkeypatch
):
    from src.model import shap_explainability as module

    root, paths, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    mask = mask_file(tmp_path / "mask.tif", paths["test_signal"])
    real_link = module.os.link

    def fail_on_ready(source, target):
        if Path(target).name == "COMPLETE.json":
            raise OSError("synthetic interrupted publication")
        return real_link(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(module.os, "link", fail_on_ready)
        with pytest.raises(OSError, match="interrupted"):
            explain_rasters(
                engine,
                paths,
                mask,
                tmp_path / "partial",
                SpatialConfig(3, "float32", -9999),
                city_id="test",
            )
    with pytest.raises(ValueError, match="Incomplete"):
        verify_bundle(tmp_path / "partial")
    explain_rasters(
        engine,
        paths,
        mask,
        tmp_path / "ready",
        SpatialConfig(3, "float32", -9999),
        city_id="test",
    )
    (tmp_path / "ready/shap_000.tif").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        validate_spatial(tmp_path / "ready")


def test_spatial_cli_config(fitted, tmp_path):
    root, paths, _ = fitted
    mask = mask_file(tmp_path / "mask.tif", paths["test_signal"])
    raw = {
        "model_directory": str(root / "artifacts"),
        "shap": vars(config()),
        "rasters": {name: str(path) for name, path in paths.items()},
        "eligible_mask": str(mask),
        "output_directory": "result",
        "spatial": {"window_size": 3, "dtype": "float32", "nodata": -9999},
        "city_id": "SYNTHETIC SOFTWARE TEST",
    }
    path = tmp_path / "shap.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    assert run_from_config(path)["valid_cells"] == 48
    validate_spatial(tmp_path / "result")


def test_all_excluded_domain_and_export_tolerance(fitted, tmp_path):
    root, paths, _ = fitted
    engine = RFExplainer(root / "artifacts", config())
    mask = mask_file(
        tmp_path / "mask.tif", paths["test_signal"], np.zeros((12, 4), dtype="uint8")
    )
    metadata = explain_rasters(
        engine,
        paths,
        mask,
        tmp_path / "empty",
        SpatialConfig(3, "float32", -9999),
        city_id="test",
        zones=zones()[:1],
        zones_crs="EPSG:32642",
    )
    assert metadata["valid_cells"] == 0
    assert validate_spatial(tmp_path / "empty")["max_saved_additivity_error"] == 0
    rows = json.loads(
        (tmp_path / "empty/zone-summaries.json").read_text(encoding="utf-8")
    )
    assert (
        rows[1]["nodata_fraction"] == 1 and rows[1]["features"][0]["importance"] is None
    )
    mask_file(mask, paths["test_signal"])
    engine.config = replace(engine.config, export_atol=0, rtol=0)
    with pytest.raises(ValueError, match="additivity"):
        explain_rasters(
            engine,
            paths,
            mask,
            tmp_path / "too-strict",
            SpatialConfig(3, "float32", -9999),
            city_id="test",
        )
    assert not (tmp_path / "too-strict").exists()


@pytest.mark.parametrize(
    "patch",
    [
        {"model_output": "log_loss"},
        {"feature_perturbation": "auto"},
        {"background_size": 3},
        {"background_selection": "holdout"},
        {"batch_size": 0},
        {"atol": -1},
        {"seed": None},
    ],
)
def test_invalid_shap_configuration(patch):
    with pytest.raises(ValueError):
        replace(config(), **patch)
