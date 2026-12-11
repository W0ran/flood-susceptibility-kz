"""Exact Jenks and map contracts on synthetic scores/models only."""

import itertools
import json
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pytest
import rasterio
import yaml
from rasterio.transform import Affine
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from test_shap_explainability import make_fixture, mask_file

from src.model.shap_explainability import _publish, sha256
from src.model.susceptibility_maps import (
    CLASS_NAMES,
    MapConfig,
    MapContext,
    _classification,
    build_maps,
    classify_scores,
    fit_jenks,
    infer_rf_scores,
    load_breaks,
    save_breaks,
    verify_maps,
)

PALETTE = ("#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026")


def settings(**patch):
    return replace(
        MapConfig(
            "training_eligible_points",
            17,
            256,
            3,
            128,
            "DEFLATE",
            "float64",
            PALETTE,
            False,
        ),
        **patch,
    )


def context():
    return MapContext("synthetic_city", "software-test", "synthetic-grid")


def known_scores():
    return np.array([0.10, 0.12, 0.30, 0.32, 0.50, 0.52, 0.70, 0.72, 0.90, 0.92])


def test_known_jenks_optimum_five_classes_repeats_and_boundaries():
    values = np.repeat(known_scores(), 3)
    result = fit_jenks(values, max_unique=20)
    np.testing.assert_allclose(result["boundaries"], [0, 0.21, 0.41, 0.61, 0.81, 1])
    assert result["within_class_sse"] == pytest.approx(0.003)
    assert result == fit_jenks(values[::-1], max_unique=20)
    assert [group["count"] for group in result["groups"]] == [6] * 5
    assert set(classify_scores(values, result["boundaries"]).compressed()) == {
        1,
        2,
        3,
        4,
        5,
    }
    cuts = np.array(result["boundaries"])[1:-1]
    np.testing.assert_array_equal(
        classify_scores(cuts, result["boundaries"]), [1, 2, 3, 4]
    )
    np.testing.assert_array_equal(
        classify_scores(np.nextafter(cuts, 1), result["boundaries"]), [2, 3, 4, 5]
    )
    np.testing.assert_array_equal(classify_scores([0, 1], result["boundaries"]), [1, 5])


@pytest.mark.parametrize(
    "values",
    [
        [0.01, 0.02, 0.09, 0.1, 0.2, 0.3, 0.7, 0.9],
        [0.01] * 20 + [0.02, 0.09, 0.1, 0.2, 0.3, 0.7, 0.9],
        [1 - 1e-9, 1 - 9e-10, 1 - 8e-10, 1 - 6e-10, 1 - 5e-10, 1 - 2e-10, 1],
    ],
)
def test_jenks_matches_independent_exhaustive_partition(values):
    values = np.array(values)
    unique = np.unique(values)
    best = np.inf
    for cuts in itertools.combinations(range(1, len(unique)), 4):
        ranges = zip((0, *cuts), (*cuts, len(unique)))
        objective = 0.0
        for start, end in ranges:
            group = values[(values >= unique[start]) & (values <= unique[end - 1])]
            objective += np.sum((group - group.mean()) ** 2)
        best = min(best, objective)
    result = fit_jenks(values, max_unique=30)
    assert result["within_class_sse"] == pytest.approx(best, rel=1e-10, abs=1e-28)


def test_five_unique_equal_values_invalid_and_resource_limit():
    result = fit_jenks([0, 0.25, 0.5, 0.75, 1], max_unique=5)
    assert np.all(np.diff(result["boundaries"]) > 0)
    for values in ([0.5] * 10, [0, 0.2, 0.4, 0.6]):
        with pytest.raises(ValueError, match="five unique"):
            fit_jenks(values, max_unique=20)
    with pytest.raises(ValueError, match="resource"):
        fit_jenks(np.linspace(0, 1, 20), max_unique=10)
    with pytest.raises(ValueError, match="No eligible"):
        fit_jenks([np.nan, np.inf, -9999], nodata=-9999, max_unique=10)
    for invalid in ([0, 0.2, 0.4, 0.6, 1.1], ["bad"]):
        with pytest.raises(ValueError):
            fit_jenks(invalid, max_unique=20)
    values = np.r_[known_scores(), np.nan, np.inf, -9999]
    classified = classify_scores(
        values,
        fit_jenks(values, nodata=-9999, max_unique=20)["boundaries"],
        nodata=-9999,
    )
    assert classified.mask[-3:].all() and classified.filled(0)[-1] == 0
    with pytest.raises(ValueError, match="strictly"):
        classify_scores([0.5], [0, 0.2, 0.2, 0.5, 0.8, 1])


def test_breaks_persistence_and_windowed_application(tmp_path):
    fitted = fit_jenks(known_scores(), max_unique=20)
    domain = {
        "mode": "training_eligible_points",
        "model_id": "synthetic",
        "split_id": "synthetic",
        "source_raster_hashes": {},
    }
    record = _classification(fitted, domain, 17)
    save_breaks(tmp_path / "breaks.json", record)
    restored = load_breaks(tmp_path / "breaks.json")
    assert restored == record
    values = np.resize(known_scores(), (13, 9))
    whole = classify_scores(values, restored["boundaries"])
    windows = np.zeros_like(whole)
    for row in range(0, 13, 3):
        windows[row : row + 3] = classify_scores(
            values[row : row + 3], restored["boundaries"]
        )
    np.testing.assert_array_equal(whole, windows)
    with pytest.raises(FileExistsError):
        save_breaks(tmp_path / "breaks.json", record)
    raw = json.loads((tmp_path / "breaks.json").read_text())
    raw["boundaries"][1] += 0.01
    (tmp_path / "breaks.json").write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="checksum"):
        load_breaks(tmp_path / "breaks.json")


@pytest.fixture(scope="module")
def model_fixture(tmp_path_factory):
    return make_fixture(tmp_path_factory.mktemp("maps-model") / "numeric")


def score_fixture(root, model_root, values=None, mask=None, transform=None):
    root.mkdir()
    with rasterio.open(model_root / "test_signal.tif") as reference:
        profile = reference.profile
    values = np.resize(known_scores(), (12, 4)) if values is None else values
    mask = np.ones(values.shape, dtype="uint8") if mask is None else mask
    profile.update(
        width=values.shape[1], height=values.shape[0], dtype="float64", nodata=-9999
    )
    if transform is not None:
        profile["transform"] = transform
    staging = root / "payload"
    staging.mkdir()
    with rasterio.open(staging / "rf_score.tif", "w", **profile) as target:
        target.write(values, 1)
    with rasterio.open(
        staging / "valid.tif", "w", **{**profile, "dtype": "uint8", "nodata": 255}
    ) as target:
        target.write(mask, 1)
    from src.model.random_forest import grid_sha256, record_sha256
    from src.model.susceptibility_maps import _grid_metadata

    model_metadata = json.loads((model_root / "artifacts/metadata.json").read_text())
    with rasterio.open(staging / "rf_score.tif") as source:
        grid = _grid_metadata(source)
    _publish(
        staging,
        root / "bundle",
        {
            "model_id": sha256(model_root / "artifacts/model.joblib"),
            "kind": "rf_score",
            **asdict(context()),
            "experiment": model_metadata["experiment"],
            "artifact_notice": "SYNTHETIC SOFTWARE TEST",
            "split_id": record_sha256(model_metadata["split"]),
            "feature_schema": model_metadata["feature_schema"],
            "positive_class": 1,
            "output_space": "class_1_rf_score",
            "grid": grid,
            "grid_sha256": grid_sha256(grid["crs"], grid["transform"], grid["shape"]),
            "fixture_notice": "Injected score fixture, not a new RF experiment",
        },
        "rf_score",
    )
    return root / "bundle"


def test_training_domain_excludes_holdout_and_metadata_repeatable(
    model_fixture, tmp_path
):
    root, _, _ = model_fixture
    bundle = score_fixture(tmp_path / "source", root)
    first = build_maps(
        root / "artifacts", bundle, tmp_path / "maps", settings(), context()
    )
    metadata = verify_maps(tmp_path / "maps")["metadata"]
    assert metadata["model_id"] == sha256(root / "artifacts/model.joblib")
    assert (
        len(metadata["class_pixel_counts"]) == 5
        and sum(metadata["class_pixel_counts"]) == 48
    )
    assert metadata["coverage"]["valid_area_m2"] == 43200
    rf_metadata = json.loads((root / "artifacts/metadata.json").read_text())
    test_records = [r for r in rf_metadata["split"] if r["split"] == "test"]
    train_ids = {r["sample_id"] for r in rf_metadata["split"] if r["split"] == "train"}
    assert set(metadata["fitting_domain"]["training_ids"]) == train_ids
    assert not {r["sample_id"] for r in test_records} & set(
        metadata["fitting_domain"]["training_ids"]
    )
    changed = np.resize(known_scores(), (12, 4))
    for row in test_records:
        changed[row["row"], row["column"]] = 0.999
    second_bundle = score_fixture(tmp_path / "changed", root, changed)
    build_maps(
        root / "artifacts",
        second_bundle,
        tmp_path / "changed-maps",
        settings(),
        context(),
    )
    before = load_breaks(tmp_path / "maps/breaks.json")
    after = load_breaks(tmp_path / "changed-maps/breaks.json")
    assert before["boundaries"] == after["boundaries"]
    assert before["jenks"] == after["jenks"]
    assert (
        before["fitting_domain"]["fit_scores_sha256"]
        == after["fitting_domain"]["fit_scores_sha256"]
    )
    repeat = build_maps(
        root / "artifacts", bundle, tmp_path / "repeat", settings(), context()
    )
    assert first == repeat
    assert (tmp_path / "maps/metadata.json").read_bytes() == (
        tmp_path / "repeat/metadata.json"
    ).read_bytes()
    assert (tmp_path / "maps/classes.tif").read_bytes() == (
        tmp_path / "repeat/classes.tif"
    ).read_bytes()


def test_fixed_breaks_cogs_overviews_mask_area_and_preview(
    model_fixture, tmp_path, monkeypatch
):
    from src.model import susceptibility_maps as module

    root, _, _ = model_fixture
    original = score_fixture(tmp_path / "small", root)
    build_maps(root / "artifacts", original, tmp_path / "first", settings(), context())
    values = np.resize(known_scores(), (512, 512))
    mask = np.ones(values.shape, dtype="uint8")
    mask[:10, :10] = 0
    values[20:30, 20:30] = -9999
    bundle = score_fixture(tmp_path / "large", root, values, mask)

    def forbidden(*args, **kwargs):
        raise AssertionError("Fixed breaks must never refit")

    monkeypatch.setattr(module, "fit_jenks", forbidden)
    configuration = settings(
        fitting_domain="fixed_breaks", window_size=64, preview=True
    )
    metadata = build_maps(
        root / "artifacts",
        bundle,
        tmp_path / "large-maps",
        configuration,
        context(),
        fixed_breaks=tmp_path / "first/breaks.json",
    )
    verified = verify_maps(tmp_path / "large-maps")
    assert metadata["coverage"]["nodata_cells"] == 200
    assert metadata["coverage"]["valid_area_m2"] == (512 * 512 - 200) * 900
    for check in verified["cog_checks"].values():
        assert (
            check["layout"] == "COG"
            and check["overviews"]
            and check["compression"] == "DEFLATE"
        )
    with (
        rasterio.open(tmp_path / "large-maps/classes.tif") as classes,
        rasterio.open(tmp_path / "large-maps/rf_score.tif") as score,
    ):
        assert classes.nodata == 0 and classes.dtypes == ("uint8",)
        assert classes.tags()["overview_resampling"] == "NEAREST"
        assert classes.read(1)[0, 0] == 0
        np.testing.assert_array_equal(
            classes.read(1),
            classify_scores(
                score.read(1, masked=True),
                load_breaks(tmp_path / "first/breaks.json")["boundaries"],
            ).filled(0),
        )
    assert (
        (tmp_path / "large-maps/diagnostic.png")
        .read_bytes()
        .startswith(b"\x89PNG\r\n\x1a\n")
    )
    assert all(
        row["name"] == name
        for row, name in zip(
            json.loads((tmp_path / "large-maps/legend.json").read_text()), CLASS_NAMES
        )
    )


def test_direct_rf_inference_without_shap_or_fit(model_fixture, tmp_path, monkeypatch):
    import shap

    root, paths, _ = model_fixture
    mask = mask_file(tmp_path / "eligible.tif", paths["test_signal"])

    def forbidden(*args, **kwargs):
        raise AssertionError("No SHAP recalculation or fitting allowed")

    monkeypatch.setattr(shap, "TreeExplainer", forbidden)
    monkeypatch.setattr(RandomForestClassifier, "fit", forbidden)
    monkeypatch.setattr(SimpleImputer, "fit", forbidden)
    infer_rf_scores(
        root / "artifacts", paths, mask, tmp_path / "direct", settings(), context()
    )
    model_id = sha256(root / "artifacts/model.joblib")
    assert (
        json.loads((tmp_path / "direct/metadata.json").read_text())["model_id"]
        == model_id
    )
    result = build_maps(
        root / "artifacts",
        tmp_path / "direct",
        tmp_path / "maps",
        settings(),
        context(),
    )
    assert result["coverage"]["valid_cells"] == 48
    verify_maps(tmp_path / "maps")


def test_bad_grids_empty_values_incomplete_corrupt_and_no_overwrite(
    model_fixture, tmp_path
):
    root, _, _ = model_fixture
    incomplete = tmp_path / "incomplete"
    incomplete.mkdir()
    with pytest.raises(ValueError, match="corrupt"):
        build_maps(
            root / "artifacts", incomplete, tmp_path / "bad", settings(), context()
        )
    bundle = score_fixture(tmp_path / "source", root)
    build_maps(root / "artifacts", bundle, tmp_path / "maps", settings(), context())
    with pytest.raises(FileExistsError):
        build_maps(root / "artifacts", bundle, tmp_path / "maps", settings(), context())
    (tmp_path / "maps/classes.tif").write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        verify_maps(tmp_path / "maps")
    (bundle / "valid.tif").write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        build_maps(
            root / "artifacts", bundle, tmp_path / "bad-source", settings(), context()
        )
    empty = score_fixture(
        tmp_path / "empty", root, mask=np.zeros((12, 4), dtype="uint8")
    )
    with pytest.raises(ValueError, match="No eligible"):
        build_maps(
            root / "artifacts", empty, tmp_path / "empty-map", settings(), context()
        )
    shifted = score_fixture(
        tmp_path / "shifted", root, transform=Affine(30, 0, 400001, 0, -30, 5700000)
    )
    with pytest.raises(ValueError, match="grid"):
        build_maps(
            root / "artifacts", shifted, tmp_path / "shifted-map", settings(), context()
        )
    constant = score_fixture(tmp_path / "constant", root, values=np.full((12, 4), 0.5))
    with pytest.raises(ValueError, match="five unique"):
        build_maps(
            root / "artifacts",
            constant,
            tmp_path / "constant-map",
            settings(),
            context(),
        )
    assert not (tmp_path / "constant-map").exists()


def test_mismatched_score_mask_grids_and_invalid_scores(model_fixture, tmp_path):
    root, _, _ = model_fixture
    for name, values in (
        ("nan_inf", np.full((12, 4), np.nan)),
        ("outside", np.full((12, 4), 1.1)),
    ):
        bundle = score_fixture(tmp_path / name, root, values=values)
        with pytest.raises(ValueError):
            build_maps(
                root / "artifacts",
                bundle,
                tmp_path / (name + "-map"),
                settings(),
                context(),
            )
    bundle = score_fixture(tmp_path / "mismatch", root)
    with rasterio.open(bundle / "valid.tif") as src:
        profile, data = src.profile, src.read(1)
    with rasterio.open(
        bundle / "valid.tif",
        "w",
        **{**profile, "transform": Affine.translation(1, 0) @ profile["transform"]},
    ) as dst:
        dst.write(data, 1)
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["files"]["valid.tif"] = sha256(bundle / "valid.tif")
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    (bundle / "COMPLETE.json").write_text(
        json.dumps(
            {"format_version": 1, "manifest_sha256": sha256(bundle / "manifest.json")}
        )
    )
    with pytest.raises(ValueError, match="transform"):
        build_maps(
            root / "artifacts", bundle, tmp_path / "mismatch-map", settings(), context()
        )


def test_cli_and_context_configuration(model_fixture, tmp_path):
    root, _, _ = model_fixture
    bundle = score_fixture(tmp_path / "source", root)
    raw = {
        "model_directory": str(root / "artifacts"),
        "score_bundle": str(bundle),
        "output_directory": "maps",
        "maps": asdict(settings()),
        "context": asdict(context()),
    }
    path = tmp_path / "maps.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    process = subprocess.run(
        [sys.executable, "-m", "src.model.susceptibility_maps", "--config", str(path)],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 0, process.stderr
    verify_maps(tmp_path / "maps")
    for city in ("petropavl", "oral", "kulsary", "atyrau"):
        assert MapContext(city, "test", "pipeline-grid").city_id == city
    with pytest.raises(ValueError, match="Astana"):
        MapContext("astana", "test", "grid")
    for patch in (
        {"fitting_domain": "whole_city"},
        {"blocksize": 65},
        {"score_dtype": "int8"},
        {"max_unique": 4},
        {"palette": ("#bad",)},
        {"allow_cross_model_fixed": True},
    ):
        with pytest.raises(ValueError):
            settings(**patch)


def test_verified_shap_bundle_input_without_shap_recalculation(
    model_fixture, tmp_path, monkeypatch
):
    import shap
    from test_shap_explainability import config as shap_settings

    from src.model.shap_explainability import (
        RFExplainer,
        SpatialConfig,
        explain_rasters,
    )

    root, paths, _ = model_fixture
    mask = mask_file(tmp_path / "eligible.tif", paths["test_signal"])
    engine = RFExplainer(root / "artifacts", shap_settings())
    explain_rasters(
        engine,
        paths,
        mask,
        tmp_path / "shap",
        SpatialConfig(3, "float32", -9999),
        city_id="synthetic_city",
        grid_id="synthetic-grid",
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Reading SHAP bundle must not recalculate SHAP")

    monkeypatch.setattr(shap, "TreeExplainer", forbidden)
    result = build_maps(
        root / "artifacts", tmp_path / "shap", tmp_path / "maps", settings(), context()
    )
    assert result["input_provenance"]["kind"] == "verified_task81_spatial"
    verify_maps(tmp_path / "maps")
    (tmp_path / "shap/COMPLETE.json").unlink()
    with pytest.raises(ValueError, match="Incomplete"):
        build_maps(
            root / "artifacts",
            tmp_path / "shap",
            tmp_path / "not-ready",
            settings(),
            context(),
        )


def test_interrupted_map_publication_rejected(model_fixture, tmp_path, monkeypatch):
    from src.model import susceptibility_maps as module

    root, _, _ = model_fixture
    bundle = score_fixture(tmp_path / "source", root)
    real_link = module.os.link

    def interrupt(source, target):
        if Path(target).name == "COMPLETE.json":
            raise OSError("synthetic interruption")
        return real_link(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(module.os, "link", interrupt)
        with pytest.raises(OSError, match="interruption"):
            build_maps(
                root / "artifacts",
                bundle,
                tmp_path / "incomplete-map",
                settings(),
                context(),
            )
    with pytest.raises(ValueError, match="Incomplete"):
        verify_maps(tmp_path / "incomplete-map")


def test_frozen_breaks_do_not_require_five_occupied_application_classes(
    model_fixture, tmp_path
):
    root, _, _ = model_fixture
    bundle = score_fixture(tmp_path / "source", root)
    build_maps(root / "artifacts", bundle, tmp_path / "original", settings(), context())
    constant = score_fixture(tmp_path / "constant", root, values=np.full((12, 4), 0.5))
    result = build_maps(
        root / "artifacts",
        constant,
        tmp_path / "fixed",
        settings(fitting_domain="fixed_breaks"),
        context(),
        fixed_breaks=tmp_path / "original/breaks.json",
    )
    assert sum(c > 0 for c in result["class_pixel_counts"]) == 1
    assert load_breaks(tmp_path / "fixed/breaks.json") == load_breaks(
        tmp_path / "original/breaks.json"
    )


@pytest.mark.parametrize("field", ["city_id", "grid_id"])
def test_source_territory_cannot_be_relabelled(model_fixture, tmp_path, field):
    root, paths, _ = model_fixture
    mask = mask_file(tmp_path / "eligible.tif", paths["test_signal"])
    infer_rf_scores(
        root / "artifacts", paths, mask, tmp_path / "direct", settings(), context()
    )
    contradictory = replace(context(), **{field: "another-territory"})
    with pytest.raises(ValueError, match=field):
        build_maps(
            root / "artifacts",
            tmp_path / "direct",
            tmp_path / "bad",
            settings(),
            contradictory,
        )
    assert not (tmp_path / "bad").exists()
    result = build_maps(
        root / "artifacts",
        tmp_path / "direct",
        tmp_path / "derived",
        settings(),
        replace(context(), run_id="new-derivative-run"),
    )
    assert result["run_id"] == "new-derivative-run"


def rehash_bundle(bundle):
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["files"] = {name: sha256(bundle / name) for name in manifest["files"]}
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    (bundle / "COMPLETE.json").write_text(
        json.dumps(
            {
                "format_version": 1,
                "manifest_sha256": sha256(bundle / "manifest.json"),
            }
        )
    )


def test_source_data_kind_must_match_model(model_fixture, tmp_path):
    root, paths, _ = model_fixture
    mask = mask_file(tmp_path / "eligible.tif", paths["test_signal"])
    bundle = tmp_path / "direct"
    infer_rf_scores(root / "artifacts", paths, mask, bundle, settings(), context())
    metadata = json.loads((bundle / "metadata.json").read_text())
    metadata["experiment"]["data_kind"] = "real"
    metadata["artifact_notice"] = "real_inputs_as_declared"
    (bundle / "metadata.json").write_text(json.dumps(metadata))
    rehash_bundle(bundle)
    with pytest.raises(ValueError, match="experiment|data_kind"):
        build_maps(root / "artifacts", bundle, tmp_path / "bad", settings(), context())


@pytest.mark.parametrize("categorical", [True, False])
def test_cog_overview_content_cannot_be_certified_by_tags(tmp_path, categorical):
    from rasterio.shutil import copy as copy_raster

    from src.model.susceptibility_maps import _check_cog

    raw, cog = tmp_path / "raw.tif", tmp_path / "wrong.tif"
    values = np.tile([1, 5] if categorical else [0.0, 1.0], (512, 256))
    with rasterio.open(
        raw,
        "w",
        driver="GTiff",
        width=512,
        height=512,
        count=1,
        dtype="uint8" if categorical else "float32",
        crs="EPSG:32642",
        transform=Affine(30, 0, 400000, 0, -30, 5700000),
    ) as target:
        target.write(values, 1)
        target.update_tags(overview_resampling="NEAREST" if categorical else "AVERAGE")
    copy_raster(
        raw,
        cog,
        driver="COG",
        COMPRESS="DEFLATE",
        BLOCKSIZE=128,
        OVERVIEW_RESAMPLING="AVERAGE" if categorical else "NEAREST",
    )
    with pytest.raises(ValueError, match="overview.*content|overview.*pixels"):
        _check_cog(cog, settings(), categorical)


def test_cog_validation_reads_bounded_overview_windows(tmp_path, monkeypatch):
    from rasterio.shutil import copy as copy_raster

    from src.model import susceptibility_maps as module

    raw, cog = tmp_path / "raw.tif", tmp_path / "correct.tif"
    with rasterio.open(
        raw,
        "w",
        driver="GTiff",
        width=769,
        height=513,
        count=1,
        dtype="uint8",
        crs="EPSG:32642",
        transform=Affine(30, 0, 400000, 0, -30, 5700000),
    ) as target:
        target.write(np.resize([1, 2, 5], (513, 769)).astype("uint8"), 1)
        target.update_tags(overview_resampling="NEAREST")
    copy_raster(
        raw,
        cog,
        driver="COG",
        COMPRESS="DEFLATE",
        BLOCKSIZE=128,
        OVERVIEW_RESAMPLING="NEAREST",
    )
    real_open = module.rasterio.open
    reads = []

    class BoundedReader:
        def __init__(self, source):
            self.source = source

        def __enter__(self):
            self.source.__enter__()
            return self

        def __exit__(self, *args):
            return self.source.__exit__(*args)

        def __getattr__(self, key):
            return getattr(self.source, key)

        def read(self, *args, **kwargs):
            window = kwargs.get("window")
            assert window is not None, "Unbounded overview read"
            assert window.width <= 128 and window.height <= 128
            reads.append(window)
            return self.source.read(*args, **kwargs)

    monkeypatch.setattr(
        module.rasterio, "open", lambda *a, **kw: BoundedReader(real_open(*a, **kw))
    )
    assert module._check_cog(cog, settings(), True)["overview_pixels_verified"]
    assert reads


def test_source_grid_metadata_is_checked_even_with_fixed_breaks(
    model_fixture, tmp_path
):
    root, _, _ = model_fixture
    bundle = score_fixture(tmp_path / "source", root)
    build_maps(root / "artifacts", bundle, tmp_path / "first", settings(), context())
    meta = json.loads((bundle / "metadata.json").read_text())
    meta["grid"]["transform"][2] += 1
    (bundle / "metadata.json").write_text(json.dumps(meta))
    rehash_bundle(bundle)
    with pytest.raises(ValueError, match="grid|Grid"):
        build_maps(
            root / "artifacts",
            bundle,
            tmp_path / "bad",
            settings(fitting_domain="fixed_breaks"),
            context(),
            fixed_breaks=tmp_path / "first/breaks.json",
        )
