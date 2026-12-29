"""Explicit synthetic TG-22 bundles and disposable PostGIS fixtures."""

import importlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from shapely.geometry import box, mapping
from src.model.random_forest import run_from_config
from src.model.shap_explainability import RFExplainer, SpatialConfig, explain_rasters, sha256
from src.model.susceptibility_maps import MapContext, build_maps
from src.storage.database import connect, migrate


@pytest.fixture(scope="session")
def bundles(tmp_path_factory):
    return make_bundles(tmp_path_factory)


def make_bundles(tmp_path_factory, *, origin=None):
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(Path(__file__).parents[1] / "model"))
        rf = importlib.import_module("test_random_forest")
        shap = importlib.import_module("test_shap_explainability")
        maps = importlib.import_module("test_susceptibility_maps")
        root = tmp_path_factory.mktemp("SYNTHETIC-TG24")
        kwargs, config = rf.inputs.__wrapped__()
        grid = kwargs["layers"]["test_signal"].transform
        if origin is not None:
            x, y = origin
            kwargs["xs"] = [v + (x - grid.c) for v in kwargs["xs"]]
            kwargs["ys"] = [v + (y - grid.f) for v in kwargs["ys"]]
            grid = grid.translation(x - grid.c, y - grid.f) @ grid
            kwargs["layers"] = {
                key: replace(layer, transform=grid) for key, layer in kwargs["layers"].items()
            }
        kwargs["labels"][::7] = 1 - kwargs["labels"][::7]
        config = replace(config, param_grid={"n_estimators": [31], "max_depth": [2]})
        path = rf.write_synthetic_config(root, kwargs, config)
        raw = yaml.safe_load(path.read_text())
        raw["context"] = {
            "city_id": "petropavl",
            "run_id": "synthetic-training",
            "grid_id": "synthetic-grid",
        }
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")
        run_from_config(path)
        paths = {f.name: root / f"{f.name}.tif" for f in kwargs["features"]}
        mask = shap.mask_file(root / "mask.tif", paths["test_signal"])
        engine = RFExplainer(root / "artifacts", shap.config())
        explain_rasters(
            engine,
            paths,
            mask,
            root / "shap",
            SpatialConfig(3, "float32", -9999),
            city_id="petropavl",
            run_id="synthetic-shap",
            grid_id="synthetic-grid",
            zones=[
                {
                    "zone_id": "synthetic-north",
                    "city_id": "petropavl",
                    "kind": "polygon",
                    "geometry": mapping(box(*(grid @ (0, 6)), *(grid @ (4, 0)))),
                }
            ],
            zones_crs="EPSG:32642",
        )
        metadata = build_maps(
            root / "artifacts",
            root / "shap",
            root / "maps",
            maps.settings(),
            MapContext("petropavl", "synthetic-maps-v1", "synthetic-grid"),
        )
        expected = {
            "city_id": "petropavl",
            "grid_id": "synthetic-grid",
            **{k: metadata["grid"][k] for k in ("crs", "transform", "shape")},
        }
        return {
            "maps": root / "maps",
            "shap": root / "shap",
            "training": root / "artifacts",
            "expected": expected,
        }


def resign(directory):
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest["files"] = {name: sha256(directory / name) for name in manifest["files"]}
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "COMPLETE.json").write_text(
        json.dumps({"format_version": 1, "manifest_sha256": sha256(directory / "manifest.json")}),
        encoding="utf-8",
    )


@pytest.fixture(scope="session")
def database_dsn():
    dsn = os.environ.get("TG24_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TG24_TEST_DATABASE_URL to a disposable PostGIS DB")
    if os.environ.get("TG24_ALLOW_SCHEMA_RESET") != "synthetic_test_only":
        pytest.fail("Explicit TG24_ALLOW_SCHEMA_RESET=synthetic_test_only required")
    with connect(dsn) as connection:
        connection.execute("DROP SCHEMA IF EXISTS flood CASCADE")
        connection.commit()
        migrate(connection)
    return dsn


@pytest.fixture
def db(database_dsn):
    with connect(database_dsn) as connection:
        with connection.transaction(force_rollback=True):
            yield connection


def boundary_feature(*, code="synthetic-district", kind="district", geometry=None, **kwargs):
    return {
        "type": "Feature",
        "geometry": mapping(geometry or box(69, 54, 70, 55)),
        "properties": {
            "city_id": "petropavl",
            "data_kind": "synthetic_test",
            "boundary_role": "administrative",
            "boundary_kind": kind,
            "admin_code": code,
            "name": "SYNTHETIC TEST BOUNDARY",
            "version": "synthetic-v1",
            "source_uri": "urn:synthetic:tg24",
            "source_sha256": "0" * 64,
            "license": "synthetic fixture",
            **kwargs,
        },
    }


def collection(*features):
    return {"type": "FeatureCollection", "crs": "EPSG:4326", "features": list(features)}
