"""Semantic and tamper tests on synthetic TG-22 output, without a database."""

import json
import shutil

import pytest
import rasterio
from conftest import boundary_feature, resign
from src.storage.artifacts import (
    read_json,
    snapshot,
    validate_maps,
    validate_shap,
    validate_training,
)
from src.storage.boundaries import validate_boundary
from src.storage.ingest import asset_uri
from src.storage.queries import locate, validate_coordinates


@pytest.mark.parametrize(
    "x,y",
    [
        (181, 0),
        (-181, 0),
        (0, 91),
        (0, -91),
        (float("nan"), 0),
        (0, float("inf")),
        ("69", 54),
        (True, 54),
        (None, 0),
    ],
)
def test_invalid_coordinates_before_database(x, y):
    with pytest.raises(ValueError):
        locate(None, x, y, boundary_version="v1")


def test_valid_coordinate_edges():
    validate_coordinates(-180, -90)
    validate_coordinates(180, 90)


def test_actual_tg22_contract_without_joblib(bundles, monkeypatch):
    import joblib

    def forbidden(*args, **kwargs):
        raise AssertionError("joblib must never be loaded by ingestion")

    monkeypatch.setattr(joblib, "load", forbidden)
    metadata, _, rows, geometry = validate_maps(bundles["maps"], bundles["expected"])
    shap, summary = validate_shap(bundles["shap"], bundles["maps"], metadata, bundles["expected"])
    assert len(rows) == 5 and geometry["type"] == "Polygon"
    assert shap["output_space"] == "class_1_rf_score"
    assert summary["zone_kind"] == "analysis_domain"
    assert summary["valid_cells"] == metadata["coverage"]["valid_cells"]
    training = validate_training(bundles["training"], metadata)
    assert training["split_id"] == metadata["split_id"]


@pytest.mark.parametrize("filename", ["COMPLETE.json", "model.joblib", "split.csv", "cohort.csv"])
def test_corrupt_training_is_never_unpickled(bundles, tmp_path, filename, monkeypatch):
    import joblib

    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("joblib loaded"))
    target = tmp_path / "bad-training"
    shutil.copytree(bundles["training"], target)
    (target / filename).write_bytes(b"damaged fixture")
    with pytest.raises(ValueError):
        validate_training(target, read_json(bundles["maps"] / "metadata.json"))


def test_resigned_training_data_kind_mismatch(bundles, tmp_path):
    target = tmp_path / "bad-training"
    shutil.copytree(bundles["training"], target)
    record = read_json(target / "metadata.json")
    record["experiment"]["data_kind"] = "real"
    (target / "metadata.json").write_text(json.dumps(record))
    resign(target)
    with pytest.raises(ValueError, match="experiment"):
        validate_training(target, read_json(bundles["maps"] / "metadata.json"))


@pytest.mark.parametrize("filename", ["COMPLETE.json", "manifest.json", "classes.tif"])
def test_incomplete_or_corrupt_bundle(bundles, tmp_path, filename):
    target = tmp_path / "broken"
    shutil.copytree(bundles["maps"], target)
    (target / filename).write_bytes(b"corrupt")
    with pytest.raises((ValueError, FileNotFoundError)):
        validate_maps(target, bundles["expected"])


@pytest.mark.parametrize(
    "key,value",
    [("city_id", "oral"), ("grid_id", "wrong"), ("shape", [4, 12]), ("crs", "EPSG:4326")],
)
def test_independent_registry_mismatch(bundles, key, value):
    with pytest.raises(ValueError, match="registry"):
        validate_maps(bundles["maps"], {**bundles["expected"], key: value})


@pytest.mark.parametrize(
    "key,value",
    [
        ("model_id", "a" * 64),
        ("split_id", "b" * 64),
        ("grid_sha256", "c" * 64),
        ("output_space", "calibrated_probability"),
        ("artifact_notice", "real_inputs_as_declared"),
    ],
)
def test_resigned_identity_tampering(bundles, tmp_path, key, value):
    target = tmp_path / "broken"
    shutil.copytree(bundles["maps"], target)
    record = read_json(target / "metadata.json")
    record[key] = value
    (target / "metadata.json").write_text(json.dumps(record), encoding="utf-8")
    resign(target)
    with pytest.raises(ValueError):
        validate_maps(target, bundles["expected"])


def test_resigned_csv_corruption(bundles, tmp_path):
    target = tmp_path / "broken"
    shutil.copytree(bundles["maps"], target)
    text = (target / "class-statistics.csv").read_text()
    (target / "class-statistics.csv").write_text(text.replace("Very low", "Invented"))
    resign(target)
    with pytest.raises(ValueError, match="statistics"):
        validate_maps(target, bundles["expected"])


def test_resigned_invalid_raster_classes(bundles, tmp_path):
    target = tmp_path / "broken"
    shutil.copytree(bundles["maps"], target)
    with rasterio.open(target / "classes.tif", "r+", IGNORE_COG_LAYOUT_BREAK="YES") as source:
        values = source.read(1)
        values[0, 0] = 6
        source.write(values, 1)
    resign(target)
    with pytest.raises(ValueError):
        validate_maps(target, bundles["expected"])


def test_resigned_shap_summary_corruption(bundles, tmp_path):
    target = tmp_path / "broken"
    shutil.copytree(bundles["shap"], target)
    rows = read_json(target / "zone-summaries.json")
    rows[0]["features"][0]["signed_shap_contribution"] += 10
    (target / "zone-summaries.json").write_text(json.dumps(rows))
    resign(target)
    metadata = read_json(bundles["maps"] / "metadata.json")
    from src.model.shap_explainability import sha256

    metadata["input_provenance"]["manifest_sha256"] = sha256(target / "manifest.json")
    with pytest.raises(ValueError, match="summary"):
        validate_shap(target, bundles["maps"], metadata, bundles["expected"])


@pytest.mark.parametrize("text", ['{"key":1,"key":2}', '{"key":NaN}', "broken"])
def test_strict_json(tmp_path, text):
    path = tmp_path / "bad.json"
    path.write_text(text)
    with pytest.raises(ValueError):
        read_json(path)


def test_snapshot_rejects_model_artifacts_and_directories(tmp_path):
    (tmp_path / "model.joblib").write_bytes(b"not trusted")
    with pytest.raises(ValueError, match="deserialization"):
        with snapshot(tmp_path):
            pass
    (tmp_path / "model.joblib").unlink()
    (tmp_path / "nested").mkdir()
    with pytest.raises(ValueError, match="subdirectories"):
        with snapshot(tmp_path):
            pass


@pytest.mark.parametrize(
    "uri",
    [
        "https://user:password@example.com/data",
        "https://example.com/x?token=secret",
        "http://example.com",
        "s3:/missing-bucket",
    ],
)
def test_asset_uris_reject_secrets(uri):
    with pytest.raises(ValueError):
        asset_uri(".", "classes.tif", uri)


@pytest.mark.parametrize(
    "properties",
    [
        {"boundary_role": "analysis_aoi"},
        {"version": ""},
        {"source_sha256": "bad"},
        {"city_id": "invented"},
    ],
)
def test_boundary_provenance_required(properties):
    with pytest.raises(ValueError):
        validate_boundary(boundary_feature(**properties))
