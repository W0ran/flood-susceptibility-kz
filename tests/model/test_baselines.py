"""Mathematical and geospatial regression tests on synthetic data only."""

import csv
import hashlib
import itertools
import json
import multiprocessing
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pytest
import rasterio
import yaml
from rasterio.crs import CRS
from rasterio.transform import Affine

from src.model.baselines import (
    SAATY_RI,
    AHPConfig,
    BaselineConfig,
    COGConfig,
    FactorConfig,
    PointSamples,
    QuantileConfig,
    RasterLayer,
    SpatialSplit,
    SplitConfig,
    TrainingSamples,
    apply_quantile_intervals,
    check_raster_grids,
    compute_ahp,
    consistency_indices,
    export_cog,
    fit_frequency_ratio,
    flood_area_metrics,
    flood_high_class_share,
    quantile_classify,
    read_raster,
    reclassify_factor,
    roc_auc,
    run_baselines,
    run_from_config,
    spatial_block_split,
    sum_frequency_ratios,
    validate_pairwise_matrix,
    validate_split,
    weighted_overlay,
)


def raster(data, mask=False, nodata=-9999, transform=None):
    return RasterLayer(
        np.ma.array(data, mask=mask),
        CRS.from_epsg(32642),
        transform or Affine(30, 0, 400000, 0, -30, 5700000),
        nodata,
    )


def consistent_matrix(weights):
    weights = np.asarray(weights, dtype=float)
    return weights[:, None] / weights[None, :]


def test_known_consistent_ahp():
    result = compute_ahp(consistent_matrix([3, 2, 1]))
    np.testing.assert_allclose(result.weights, [0.5, 1 / 3, 1 / 6], atol=1e-12)
    assert result.weights.sum() == pytest.approx(1)
    assert result.lambda_max == pytest.approx(3)
    assert result.ci == pytest.approx(0, abs=1e-12)
    assert result.cr == pytest.approx(0, abs=1e-12)
    assert result.consistent


def test_known_inconsistent_ahp():
    matrix = np.array([[1, 9, 1 / 9], [1 / 9, 1, 9], [9, 1 / 9, 1]])
    result = compute_ahp(matrix)
    expected_lambda = 1 + 9 + 1 / 9
    np.testing.assert_allclose(result.weights, np.full(3, 1 / 3))
    assert result.lambda_max == pytest.approx(expected_lambda)
    assert result.ci == pytest.approx((expected_lambda - 3) / 2)
    assert result.cr == pytest.approx(result.ci / 0.58)
    assert not result.consistent


@pytest.mark.parametrize("size", range(1, 16))
def test_documented_ri_sizes_and_normalization(size):
    result = compute_ahp(consistent_matrix(np.arange(1, size + 1)))
    expected = np.arange(1, size + 1) / np.arange(1, size + 1).sum()
    np.testing.assert_allclose(result.weights, expected, atol=1e-12)
    assert result.cr == pytest.approx(0, abs=1e-12)
    assert result.lambda_max == pytest.approx(size)
    if size > 2:
        ci, cr = consistency_indices(size + (size - 1) * 0.05, size)
        assert ci == pytest.approx(0.05)
        assert cr == pytest.approx(0.05 / SAATY_RI[size])


def test_cr_threshold_is_strict():
    cyclic = np.array([[1, 1.2, 1 / 1.2], [1 / 1.2, 1, 1.2], [1.2, 1 / 1.2, 1]])
    result = compute_ahp(cyclic)
    assert result.cr < 0.1
    assert not compute_ahp(cyclic, AHPConfig(cr_threshold=result.cr)).consistent
    with pytest.raises(ValueError, match="at most"):
        compute_ahp(cyclic, AHPConfig(cr_threshold=0.2))
    with pytest.raises(ValueError, match="1..15"):
        compute_ahp(np.ones((16, 16)))


@pytest.mark.parametrize(
    "matrix",
    [
        [],
        [[1, 2, 3], [0.5, 1, 4]],
        [[1, 0], [1, 1]],
        [[1, -2], [-0.5, 1]],
        [[2, 2], [0.5, 1]],
        [[1, 2], [0.4, 1]],
        [[1, np.nan], [1, 1]],
        [[1, np.inf], [1, 1]],
    ],
)
def test_invalid_pairwise_matrices(matrix):
    with pytest.raises(ValueError):
        validate_pairwise_matrix(matrix)


def test_frequency_ratio_uses_pixel_area_not_sample_counts():
    layer = raster([[1, 1, 1, 2], [1, 1, 1, 2]])
    # Classes occupy 75% and 25% of the valid raster; flood points split 50/50.
    train = TrainingSamples(np.array([[0, 0], [0, 3], [1, 0]]), np.array([1, 1, 0]))
    result = fit_frequency_ratio(layer, train, [1, 2, 3])
    assert result.area_pixels == {1: 6, 2: 2, 3: 0}
    assert result.flood_counts == {1: 1, 2: 1, 3: 0}
    assert result.ratios == {1: pytest.approx(2 / 3), 2: pytest.approx(2), 3: None}
    assert result.total_area_pixels == 8
    assert result.total_flood_points == 2


def test_fr_zero_flood_count_in_present_class_is_zero():
    layer = raster([[1, 2], [1, 2]])
    train = TrainingSamples(np.array([[0, 0]]), np.array([1]))
    result = fit_frequency_ratio(layer, train, [1, 2])
    assert result.ratios == {1: 2, 2: 0}


def test_fr_excludes_nodata_from_area_denominator():
    layer = raster([[1, 1, 2], [255, np.nan, 2]], nodata=255)
    train = TrainingSamples(np.array([[0, 0], [0, 2]]), np.array([1, 1]))
    result = fit_frequency_ratio(layer, train, [1, 2])
    assert result.total_area_pixels == 4
    assert result.ratios == {1: 1, 2: 1}
    excluded = fit_frequency_ratio(
        layer,
        TrainingSamples(np.array([[0, 0]]), np.array([1])),
        [1, 2],
        np.array([[True, True, False], [False, False, False]]),
    )
    assert excluded.area_pixels == {1: 2, 2: 0}
    assert excluded.ratios == {1: 1, 2: None}


@pytest.mark.parametrize(
    "case", ["no_area", "no_flood", "invalid_point", "unknown_class", "geographic"]
)
def test_fr_rejects_undefined_inputs(case):
    layer = raster([[1, 2], [1, 2]])
    train = TrainingSamples(np.array([[0, 0]]), np.array([1]))
    classes = [1, 2]
    if case == "no_area":
        layer = raster([[1, 2]], mask=True)
    elif case == "no_flood":
        train = TrainingSamples(train.pixels, np.array([0]))
    elif case == "invalid_point":
        layer = raster([[1, 2], [1, 2]], mask=[[True, False], [False, False]])
    elif case == "unknown_class":
        classes = [1]
    else:
        layer = replace(layer, crs=CRS.from_epsg(4326))
    with pytest.raises(ValueError):
        fit_frequency_ratio(layer, train, classes)


def test_overlay_and_fr_sum_known_values_and_common_mask():
    first = raster([[1, 2], [2, 1]])
    second = raster([[2, 1], [2, 1]], mask=[[False, False], [False, True]])
    layers = {"a": first, "b": second}
    index = weighted_overlay(
        layers,
        [0.75, 0.25],
        {"a": {1: 1, 2: 5}, "b": {1: 1, 2: 5}},
        -9999,
    )
    np.testing.assert_allclose(index.data.compressed(), [2, 4, 5])
    assert index.data.mask.tolist() == [[False, False], [False, True]]
    train = TrainingSamples(np.array([[0, 0], [0, 1]]), np.array([1, 1]))
    mask = first.valid & second.valid
    fitted = {
        name: fit_frequency_ratio(layer, train, [1, 2], mask)
        for name, layer in layers.items()
    }
    result = sum_frequency_ratios(layers, fitted, -9999)
    # a: FR(1)=1.5, FR(2)=0.75; b: FR(1)=1.5, FR(2)=0.75.
    np.testing.assert_allclose(result.data.compressed(), [2.25, 2.25, 1.5])
    assert result.data.mask[1, 1]


def test_reclassification_uses_configured_boundaries_and_scores():
    layer = raster([[-5, 0, 9, 10, 20, 255]], nodata=255)
    config = FactorConfig((10, 20, 30), (5, 3, 1), (0, 10))
    output = reclassify_factor(layer, config)
    np.testing.assert_array_equal(output.data.compressed(), [10, 20, 20, 30, 30])
    assert output.data.mask[0, 5]
    with pytest.raises(ValueError, match="boundaries"):
        reclassify_factor(layer, replace(config, boundaries=(10, 0)))


def test_group_split_is_shared_deterministic_and_disjoint():
    blocks = np.repeat([f"block-{i:02}" for i in range(10)], 2)
    labels = np.tile([0, 1], 10)
    config = SplitConfig(test_fraction=0.3, seed=17)
    split = spatial_block_split(blocks, labels, config)
    again = spatial_block_split(blocks, labels, config)
    np.testing.assert_array_equal(split.train_indices, again.train_indices)
    np.testing.assert_array_equal(split.test_indices, again.test_indices)
    assert len(split.test_indices) == 6
    assert len(set(blocks[split.test_indices])) == 3
    assert not set(blocks[split.train_indices]) & set(blocks[split.test_indices])
    assert set(labels[split.train_indices]) == set(labels[split.test_indices]) == {0, 1}
    with pytest.raises(ValueError, match="overlap"):
        validate_split(
            SpatialSplit(np.array([0, 2]), np.array([1, 3])),
            np.array(["a", "a", "b", "b"]),
            np.array([0, 1, 0, 1]),
        )


def test_infeasible_split_and_missing_block_ids():
    with pytest.raises(ValueError, match="both classes"):
        spatial_block_split(np.array(["a", "a", "b", "b"]), np.array([0, 0, 1, 1]))
    with pytest.raises(ValueError, match="block_id"):
        spatial_block_split(np.array(["a", "", "b", "b"]), np.array([0, 1, 0, 1]))


def baseline_inputs():
    # Each row is a spatial block; both labels occur in every block.
    layer = raster(np.tile([1, 2], (10, 1)))
    samples = PointSamples(
        np.array([(row, col) for row in range(10) for col in range(2)]),
        np.tile([0, 1], 10),
        np.repeat([f"b{i:02}" for i in range(10)], 2),
    )
    config = BaselineConfig(
        {"a": FactorConfig((1, 2), (1, 5)), "b": FactorConfig((1, 2), (1, 5))},
        consistent_matrix([3, 1]),
    )
    return {"a": layer, "b": layer}, samples, config


def test_models_share_split_and_heldout_labels_cannot_change_fr():
    layers, samples, config = baseline_inputs()
    split = spatial_block_split(samples.block_ids, samples.labels, config.split)
    result = run_baselines(layers, samples, config, split=split)
    assert result.split is split
    assert result.metrics["ahp"]["auc"] == result.metrics["fr"]["auc"] == 1
    labels = samples.labels.copy()
    labels[split.test_indices] = 1 - labels[split.test_indices]
    changed = run_baselines(
        layers, replace(samples, labels=labels), config, split=split
    )
    assert result.frequency_ratios == changed.frequency_ratios
    np.testing.assert_array_equal(result.fr_index.data, changed.fr_index.data)
    np.testing.assert_array_equal(result.ahp_index.data, changed.ahp_index.data)
    assert changed.metrics["ahp"]["auc"] == changed.metrics["fr"]["auc"] == 0
    assert set(result.split.test_indices) == set(changed.split.test_indices)


def test_run_rejects_inconsistent_matrix_and_nodata_samples():
    layers, samples, config = baseline_inputs()
    with pytest.raises(ValueError, match="normalized"):
        run_baselines(layers, samples, replace(config, pairwise_matrix=np.ones((3, 3))))
    invalid = dict(layers)
    invalid["a"] = raster(np.tile([1, 2], (10, 1)), mask=True)
    with pytest.raises(ValueError, match="common valid"):
        run_baselines(invalid, samples, config)
    layers["c"] = layers["a"]
    specs = dict(config.factors)
    specs["c"] = specs["a"]
    cyclic = np.array([[1, 9, 1 / 9], [1 / 9, 1, 9], [9, 1 / 9, 1]])
    with pytest.raises(ValueError, match="inconsistent"):
        run_baselines(
            layers, samples, replace(config, factors=specs, pairwise_matrix=cyclic)
        )


def test_quantiles_known_five_classes():
    layer = raster(np.arange(1, 11).reshape(2, 5))
    result = quantile_classify(layer)
    np.testing.assert_allclose(result.boundaries, [2.8, 4.6, 6.4, 8.2])
    np.testing.assert_array_equal(
        result.raster.data, [[1, 1, 2, 2, 3], [3, 4, 4, 5, 5]]
    )
    assert result.effective_classes == 5


def test_quantile_ties_are_not_jittered_and_nodata_is_preserved():
    values = np.array([[0] * 8 + [1, 2, -9999]], dtype=float)
    layer = raster(values)
    original = layer.data.copy()
    result = quantile_classify(layer)
    np.testing.assert_array_equal(layer.data, original)
    assert len(set(result.raster.data.data[0, :8])) == 1
    assert result.raster.data[0, 8] == result.raster.data[0, 9] == 5
    assert result.raster.data[0, 0] == 1
    assert result.raster.data.mask[0, 10]
    assert result.effective_classes == 2
    constant = quantile_classify(raster(np.ones((2, 2))))
    assert constant.effective_classes == 1
    np.testing.assert_array_equal(constant.raster.data, np.full((2, 2), 3))
    with pytest.raises(ValueError):
        quantile_classify(layer, QuantileConfig(nodata=1))


@pytest.mark.parametrize("mismatch", ["crs", "dimensions", "resolution", "transform"])
def test_grid_mismatches(mismatch):
    first = raster(np.ones((2, 2)))
    if mismatch == "crs":
        second = replace(first, crs=CRS.from_epsg(32639))
    elif mismatch == "dimensions":
        second = raster(np.ones((3, 2)))
    elif mismatch == "resolution":
        second = replace(first, transform=Affine(60, 0, 400000, 0, -60, 5700000))
    else:
        second = replace(first, transform=Affine.translation(0.01, 0) @ first.transform)
    with pytest.raises(ValueError, match=f"(?i){mismatch}"):
        check_raster_grids((first, second))


def test_auc_and_high_flood_share_known_answers():
    assert roc_auc([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8]) == pytest.approx(0.75)
    assert roc_auc([0, 1], [0.5, 0.5]) == pytest.approx(0.5)
    classes = raster([[1, 4], [5, 3]], nodata=0)
    flood = raster([[1, 1], [1, 255]], nodata=255)
    assert flood_high_class_share(classes, flood) == pytest.approx(2 / 3)


@pytest.mark.parametrize(
    "dtype,nodata", [("float32", -9999), ("float64", np.nan), ("uint8", 255)]
)
def test_cog_roundtrip_layout_and_georeferencing(tmp_path, dtype, nodata):
    data = np.arange(64 * 64).reshape(64, 64) % 200
    layer = raster(data.astype(dtype), mask=np.eye(64, dtype=bool), nodata=nodata)
    output = tmp_path / "synthetic.tif"
    export_cog(output, layer, COGConfig(dtype=dtype, blocksize=128))
    with rasterio.open(output) as source:
        assert source.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert source.crs == layer.crs
        assert source.transform == layer.transform
        assert source.res == (30, 30)
        assert source.shape == (64, 64)
        assert np.isnan(source.nodata) if np.isnan(nodata) else source.nodata == nodata
        result = source.read(1, masked=True)
    np.testing.assert_array_equal(result.mask, layer.data.mask)
    np.testing.assert_allclose(result.compressed(), layer.data.compressed())


def test_cog_rejects_lossy_integer_cast_and_nodata_collision(tmp_path):
    with pytest.raises(ValueError, match="integer dtype"):
        export_cog(tmp_path / "bad.tif", raster([[1.5]]), COGConfig(dtype="uint8"))
    with pytest.raises(ValueError, match="collides"):
        export_cog(
            tmp_path / "bad.tif",
            # Valid 1.00000001 rounds to the float32 nodata sentinel 1.
            raster([[1.00000001]], nodata=1.0),
            COGConfig(dtype="float32"),
        )


@pytest.mark.parametrize("index_nodata", [-9999.0, float("nan")])
def test_yaml_runner_on_synthetic_files_only(tmp_path, index_nodata):
    layers, samples, _ = baseline_inputs()
    export_cog(tmp_path / "factor.tif", layers["a"], COGConfig(dtype="int16"))
    export_cog(
        tmp_path / "reference.tif",
        raster(np.tile([0, 1], (10, 1)), nodata=255),
        COGConfig(dtype="uint8"),
    )
    points = tmp_path / "samples.csv"
    with points.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("x", "y", "label", "block_id"))
        for pixel, label, block in zip(
            samples.pixels, samples.labels, samples.block_ids
        ):
            x, y = rasterio.transform.xy(layers["a"].transform, *pixel)
            writer.writerow((x, y, label, block))
    raw = {
        "index_nodata": index_nodata,
        "factors": {
            "synthetic": {"path": "factor.tif", "classes": [1, 2], "scores": [1, 5]}
        },
        "pairwise_matrix": [[1]],
        "split": {"test_fraction": 0.3, "seed": 17},
        "inventory": {
            "points": "samples.csv",
            "mask": "reference.tif",
            "crs": "EPSG:32642",
            "x_column": "x",
            "y_column": "y",
            "label_column": "label",
            "block_column": "block_id",
        },
        "output": {
            "directory": "results",
            "index_cog": {"dtype": "float32"},
            "class_cog": {"dtype": "uint8"},
        },
    }
    config_path = tmp_path / "synthetic.yaml"
    config_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    result = run_from_config(config_path)
    metadata = json.loads((tmp_path / "results/metadata.json").read_text())
    assert metadata["train_points"] == 14
    assert metadata["test_points"] == 6
    assert metadata["metrics"]["ahp"]["auc"] == 1
    assert metadata["qgis_visual_check"] == "pending"
    assert metadata["factor_order"] == ["synthetic"]
    assert metadata["output_dtypes"]["ahp_index"] == "float32"
    assert metadata["output_dtypes"]["fr_index"] == "float32"
    for model in ("ahp", "fr"):
        saved_index = read_raster(tmp_path / f"results/{model}_index.tif")
        saved_classes = read_raster(tmp_path / f"results/{model}_classes.tif")
        area = metadata["metrics"][model]
        assert area["total_reference_flood_pixels"] == 10
        assert area["model_covered_flood_pixels"] == 10
        assert area["high_very_high_flood_pixels"] == 10
        assert area["model_coverage_ratio"] == 1
        assert area["conditional_high_very_high_share"] == 1
        assert area["overall_high_very_high_capture"] == 1
        table = metadata["quantile_classification"][model]["intervals"]
        restored = apply_quantile_intervals(saved_index, table)
        np.testing.assert_array_equal(restored.data, saved_classes.data)
        test = samples.pixels[result.split.test_indices]
        assert metadata["metrics"][model]["auc"] == roc_auc(
            samples.labels[result.split.test_indices],
            saved_index.data.data[test[:, 0], test[:, 1]],
        )
    assert yaml.safe_load(metadata["configuration_yaml"])["factors"] == raw["factors"]
    assert len(list((tmp_path / "results").glob("*.tif"))) == 4
    np.testing.assert_allclose(
        read_raster(tmp_path / "results/ahp_index.tif").data, result.ahp_index.data
    )
    with pytest.raises(FileExistsError):
        run_from_config(config_path)


def test_invalid_or_degenerate_transform_is_rejected(tmp_path):
    layer = raster([[1, 2]], transform=Affine(0, 0, 0, 0, -30, 0))
    with pytest.raises(ValueError, match="invertible"):
        check_raster_grids((layer,))
    with pytest.raises(ValueError, match="invertible"):
        export_cog(tmp_path / "invalid.tif", layer)
    training = TrainingSamples(np.array([[0, 0]]), np.array([1]))
    with pytest.raises(ValueError, match="invertible"):
        fit_frequency_ratio(layer, training, [1, 2])


def test_index_nodata_collision_is_not_silently_masked():
    layer = raster([[1, 2]])
    with pytest.raises(ValueError, match="collides"):
        weighted_overlay({"a": layer}, [1], {"a": {1: 0, 2: 1}}, nodata=0)


def test_cog_cannot_overwrite_existing_file(tmp_path):
    destination = tmp_path / "existing.tif"
    destination.write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        export_cog(destination, raster([[1]]))
    assert destination.read_bytes() == b"preserve"


def test_empty_template_fails_before_writing_outputs(tmp_path):
    config_path = tmp_path / "unconfigured.yaml"
    config_path.write_text("factors: {}\npairwise_matrix: null\n", encoding="utf-8")
    with pytest.raises(ValueError, match="TG-16"):
        run_from_config(config_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["unconfigured.yaml"]


def test_cog_rejects_lossy_compression(tmp_path):
    with pytest.raises(ValueError, match="lossless"):
        export_cog(
            tmp_path / "lossy.tif", raster([[1, 2]]), COGConfig(compression="JPEG")
        )


@pytest.mark.parametrize("sizes", [(70, 10, 10, 10), (4, 6, 8, 10), (2, 2, 2)])
def test_split_finds_global_best_point_fraction(sizes):
    blocks = np.concatenate([np.repeat(f"b{i}", size) for i, size in enumerate(sizes)])
    labels = np.concatenate([np.tile([0, 1], size // 2) for size in sizes])
    split = spatial_block_split(blocks, labels, SplitConfig(seed=123))
    possible_errors = [
        abs(
            sum(size for size, selected in zip(sizes, choice) if selected) / sum(sizes)
            - 0.3
        )
        for choice in itertools.product((False, True), repeat=len(sizes))
        if any(choice) and not all(choice)
    ]
    assert abs(len(split.test_indices) / len(labels) - 0.3) == pytest.approx(
        min(possible_errors)
    )
    assert not set(blocks[split.train_indices]) & set(blocks[split.test_indices])
    assert set(labels[split.train_indices]) == set(labels[split.test_indices]) == {0, 1}
    if sizes == (70, 10, 10, 10):
        assert len(split.test_indices) == 30
        assert set(blocks[split.test_indices]) == {"b1", "b2", "b3"}


def test_split_state_limit_does_not_claim_an_optimum():
    with pytest.raises(ValueError, match="max_states"):
        spatial_block_split(
            np.array(["a", "a", "b", "b"]),
            np.array([0, 1, 0, 1]),
            SplitConfig(max_states=1),
        )


def test_split_preserves_single_class_blocks_and_both_cohorts():
    blocks = np.array(["a", "a", "b", "b", "c", "c", "d", "d"])
    labels = np.array([0, 0, 1, 1, 0, 0, 1, 1])
    split = spatial_block_split(blocks, labels)
    validate_split(split, blocks, labels)
    assert (
        len(split.test_indices) == 4
    )  # 30% is impossible with these block constraints.


def test_flood_area_metrics_keep_uncovered_reference_in_denominator():
    mask = np.ones((10, 10), dtype=bool)
    mask[0, 0] = False
    classes = raster(np.full((10, 10), 5), mask=mask, nodata=0)
    reference = raster(np.ones((10, 10), dtype=np.uint8), nodata=255)
    result = flood_area_metrics(classes, reference)
    assert result.total_reference_flood_pixels == 100
    assert result.model_covered_flood_pixels == 1
    assert result.high_very_high_flood_pixels == 1
    assert result.model_coverage_ratio == pytest.approx(0.01)
    assert result.conditional_high_very_high_share == 1
    assert result.overall_high_very_high_capture == pytest.approx(0.01)
    assert flood_high_class_share(classes, reference) == 1


def test_flood_area_explicit_domain_and_zero_coverage():
    classes = raster(np.full((10, 10), 5), mask=True, nodata=0)
    reference = raster(np.ones((10, 10), dtype=int))
    domain = raster(np.column_stack((np.ones((10, 5)), np.zeros((10, 5)))))
    result = flood_area_metrics(classes, reference, domain)
    assert result.total_reference_flood_pixels == 50
    assert result.model_covered_flood_pixels == result.high_very_high_flood_pixels == 0
    assert result.model_coverage_ratio == result.overall_high_very_high_capture == 0
    assert result.conditional_high_very_high_share is None
    json.dumps(asdict(result), allow_nan=False)


def test_flood_area_reference_nodata_and_nonflood_are_not_in_denominator():
    classes = raster([[5, 4], [1, 5]], nodata=0)
    reference = raster([[1, 1], [0, 255]], nodata=255)
    result = flood_area_metrics(classes, reference)
    assert result.total_reference_flood_pixels == 2
    assert result.model_coverage_ratio == result.conditional_high_very_high_share == 1


@pytest.mark.parametrize(
    "values",
    [
        [0] * 8 + [1, 2],
        [0, 0, 1, 2],
        [7] * 10,
        list(range(1, 11)),
        [-5, -5, 0, 0, 1, 1, 4, 4, 8, 8],
    ],
)
def test_quantile_interval_json_exactly_restores_classes(values):
    source = raster([values + [-9999]])
    original = source.data.copy()
    result = quantile_classify(source)
    table = json.loads(
        json.dumps([asdict(row) for row in result.intervals], allow_nan=False)
    )
    restored = apply_quantile_intervals(source, table)
    np.testing.assert_array_equal(restored.data, result.raster.data)
    np.testing.assert_array_equal(restored.data.mask, result.raster.data.mask)
    np.testing.assert_array_equal(source.data, original)
    assert sum(row["pixel_count"] for row in table) == len(values)
    for number in np.unique(result.raster.data.compressed()):
        assert sum(
            row["pixel_count"] for row in table if row["class_number"] == number
        ) == np.count_nonzero(result.raster.data.compressed() == number)
    assert table[0]["lower_bound"] is None
    assert table[-1]["upper_bound"] is None
    if len(set(values)) == 1:
        assert table == [
            {
                "lower_bound": None,
                "upper_bound": None,
                "lower_inclusive": False,
                "upper_inclusive": False,
                "class_number": 3,
                "pixel_count": 10,
            }
        ]


@pytest.mark.parametrize("field", ["rtol", "atol"])
@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan"), -1e-8])
def test_ahp_rejects_nonfinite_and_negative_tolerances(field, value):
    options = replace(AHPConfig(), **{field: value})
    with pytest.raises(ValueError, match="tolerances"):
        validate_pairwise_matrix([[1, 2], [0.5, 1]], options)
    # Configuration is rejected before attempting to inspect a malformed matrix.
    with pytest.raises(ValueError, match="tolerances"):
        validate_pairwise_matrix(None, options)


@pytest.mark.parametrize("value", [0.0, 1e-10, 1e-7])
def test_ahp_accepts_finite_nonnegative_tolerances(value):
    result = compute_ahp([[1, 2], [0.5, 1]], AHPConfig(rtol=value, atol=value))
    np.testing.assert_allclose(result.weights, [2 / 3, 1 / 3])
    assert result.cr == 0


@pytest.mark.parametrize("dtype,expected_auc", [("float32", 0.5), ("float64", 1.0)])
def test_auc_matches_persisted_output_precision(tmp_path, dtype, expected_auc):
    layers, samples, config = baseline_inputs()
    close_scores = {name: FactorConfig((1, 2), (1.0, 1.00000001)) for name in layers}
    config = replace(config, factors=close_scores, index_cog=COGConfig(dtype=dtype))
    result = run_baselines(layers, samples, config)
    destination = tmp_path / "index.tif"
    export_cog(destination, result.ahp_index, config.index_cog)
    saved = read_raster(destination)
    selected = samples.pixels[result.split.test_indices]
    saved_auc = roc_auc(
        samples.labels[result.split.test_indices],
        saved.data.data[selected[:, 0], selected[:, 1]],
    )
    assert result.metrics["ahp"]["auc"] == saved_auc == expected_auc
    assert result.metrics["ahp"]["output_dtype"] == saved.data.dtype.name == dtype


def test_cog_sequential_attempt_preserves_complete_original(tmp_path):
    destination = tmp_path / "index.tif"
    export_cog(destination, raster(np.full((256, 256), 11)), COGConfig(blocksize=128))
    original = destination.read_bytes()
    with pytest.raises(FileExistsError):
        export_cog(destination, raster(np.full((256, 256), 22)))
    assert destination.read_bytes() == original
    assert list(tmp_path.iterdir()) == [destination]
    with rasterio.open(destination) as source:
        assert source.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert source.overviews(1) == [2]
        assert np.all(source.read(1) == 11)


def _parallel_cog_worker(destination, marker, barrier, first_written, queue):
    from src.model import baselines

    real_copy = baselines.copy_raster

    def synchronized_copy(*args, **kwargs):
        # Both processes have passed the early exists check before either writes.
        # Serializing GDAL writes then exposes the old TOCTOU overwrite reliably.
        barrier.wait(timeout=20)
        if marker == 22 and not first_written.wait(timeout=20):
            raise RuntimeError("First synthetic writer did not finish")
        result = real_copy(*args, **kwargs)
        if marker == 11:
            first_written.set()
        return result

    baselines.copy_raster = synchronized_copy
    try:
        baselines.export_cog(
            destination,
            raster(np.full((256, 256), marker)),
            baselines.COGConfig(blocksize=128),
        )
        status = "ok"
    except FileExistsError:
        status = "exists"
    except (OSError, RuntimeError, ValueError) as error:
        queue.put(("error", marker, repr(error)))
        return
    queue.put(
        (status, marker, hashlib.sha256(Path(destination).read_bytes()).hexdigest())
    )


def test_cog_two_processes_publish_once_without_overwrite(tmp_path):
    destination = tmp_path / "race.tif"
    context = multiprocessing.get_context("spawn")
    barrier, first_written, queue = context.Barrier(2), context.Event(), context.Queue()
    processes = [
        context.Process(
            target=_parallel_cog_worker,
            args=(str(destination), marker, barrier, first_written, queue),
        )
        for marker in (11, 22)
    ]
    for process in processes:
        process.start()
    try:
        results = [queue.get(timeout=30) for _ in processes]
    finally:
        for process in processes:
            process.join(timeout=10)
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
    assert [process.exitcode for process in processes] == [0, 0]
    assert sorted(row[0] for row in results) == ["exists", "ok"], results
    winner = next(row[1] for row in results if row[0] == "ok")
    final_hash = hashlib.sha256(destination.read_bytes()).hexdigest()
    assert all(row[2] == final_hash for row in results)
    with rasterio.open(destination) as source:
        assert np.all(source.read(1) == winner)
        assert source.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
    assert list(tmp_path.iterdir()) == [destination]
    queue.close()
    queue.join_thread()


def test_cog_late_existing_file_is_not_overwritten(tmp_path, monkeypatch):
    from src.model import baselines

    destination = tmp_path / "late.tif"
    real_link = baselines.os.link

    def intervening_writer(source, target):
        Path(target).write_bytes(b"other-process-original")
        return real_link(source, target)

    monkeypatch.setattr(baselines.os, "link", intervening_writer)
    with pytest.raises(FileExistsError):
        export_cog(destination, raster([[1, 2]]))
    assert destination.read_bytes() == b"other-process-original"
    assert list(tmp_path.iterdir()) == [destination]


def test_cog_cleans_staging_after_gdal_error(tmp_path, monkeypatch):
    from src.model import baselines

    def broken_copy(source, destination, **options):
        Path(destination).write_bytes(b"partial")
        Path(str(destination) + ".ovr").write_bytes(b"partial-overview")
        raise RuntimeError("synthetic GDAL failure")

    monkeypatch.setattr(baselines, "copy_raster", broken_copy)
    with pytest.raises(RuntimeError, match="synthetic GDAL failure"):
        export_cog(tmp_path / "failed.tif", raster([[1, 2]]))
    assert list(tmp_path.iterdir()) == []


def test_cog_fails_closed_when_hard_links_are_unavailable(tmp_path, monkeypatch):
    from src.model import baselines

    def unsupported_link(source, destination):
        raise OSError("synthetic filesystem without hard links")

    monkeypatch.setattr(baselines.os, "link", unsupported_link)
    with pytest.raises(OSError, match="without hard links"):
        export_cog(tmp_path / "failed.tif", raster([[1, 2]]))
    assert list(tmp_path.iterdir()) == []
