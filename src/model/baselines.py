"""Independent AHP/FR kernels. No city-specific weights or factor thresholds."""

from __future__ import annotations

import argparse
import csv
import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np
import rasterio
import yaml
from rasterio.crs import CRS
from rasterio.io import MemoryFile
from rasterio.shutil import copy as copy_raster
from rasterio.transform import Affine
from rasterio.warp import transform as transform_coordinates

# Saaty (1980), reproduced in CDOT-2011-13, Table A4, PDF page 81:
# https://rosap.ntl.bts.gov/view/dot/23402/dot_23402_DS1.pdf#page=81
SAATY_RI = dict(
    enumerate(
        (
            0.0,
            0.0,
            0.58,
            0.90,
            1.12,
            1.24,
            1.32,
            1.41,
            1.45,
            1.49,
            1.51,
            1.48,
            1.56,
            1.57,
            1.59,
        ),
        start=1,
    )
)


@dataclass(frozen=True)
class AHPConfig:
    cr_threshold: float = 0.1
    rtol: float = 1e-7
    atol: float = 1e-10


@dataclass(frozen=True)
class SplitConfig:
    test_fraction: float = 0.3
    seed: int = 42
    max_states: int = 100000


@dataclass(frozen=True)
class QuantileConfig:
    n_classes: int = 5
    method: str = "linear"
    nodata: int = 0


@dataclass(frozen=True)
class COGConfig:
    dtype: str | None = None
    compression: str = "DEFLATE"
    blocksize: int = 256
    overview_resampling: str = "NEAREST"


@dataclass(frozen=True)
class FactorConfig:
    classes: tuple[int, ...]
    scores: tuple[float, ...]
    # Internal boundaries: [-inf, b0), [b0, b1), ..., [bn, inf).
    # None means that the input already contains categorical class identifiers.
    boundaries: tuple[float, ...] | None = None


@dataclass(frozen=True)
class BaselineConfig:
    factors: Mapping[str, FactorConfig]
    pairwise_matrix: np.ndarray
    ahp: AHPConfig = field(default_factory=AHPConfig)
    split: SplitConfig = field(default_factory=SplitConfig)
    quantiles: QuantileConfig = field(default_factory=QuantileConfig)
    index_nodata: float = -9999.0
    index_cog: COGConfig = field(default_factory=lambda: COGConfig(dtype="float32"))
    class_cog: COGConfig = field(default_factory=lambda: COGConfig(dtype="uint8"))


@dataclass(frozen=True)
class AHPResult:
    weights: np.ndarray
    lambda_max: float
    ci: float
    cr: float
    consistent: bool


@dataclass(frozen=True)
class RasterLayer:
    data: np.ma.MaskedArray
    crs: CRS
    transform: Affine
    nodata: float | int | None = None

    def __post_init__(self):
        object.__setattr__(self, "data", np.ma.array(self.data, copy=False))

    @property
    def resolution(self):
        return (
            float(np.hypot(self.transform.a, self.transform.d)),
            float(np.hypot(self.transform.b, self.transform.e)),
        )

    @property
    def valid(self):
        values = np.asarray(self.data.data)
        valid = ~np.ma.getmaskarray(self.data) & np.isfinite(values)
        if self.nodata is not None:
            valid &= values != self.nodata
        return valid


@dataclass(frozen=True)
class PointSamples:
    pixels: np.ndarray  # Nx2 integer (row, column), in the factor grid.
    labels: np.ndarray
    block_ids: np.ndarray


@dataclass(frozen=True)
class TrainingSamples:
    """Only the training subset; FR fitting never receives held-out labels."""

    pixels: np.ndarray
    labels: np.ndarray


@dataclass(frozen=True)
class SpatialSplit:
    train_indices: np.ndarray
    test_indices: np.ndarray

    def training_samples(self, samples):
        return TrainingSamples(
            np.array(samples.pixels[self.train_indices], copy=True),
            np.array(samples.labels[self.train_indices], copy=True),
        )


@dataclass(frozen=True)
class FRResult:
    ratios: Mapping[int, float | None]
    area_pixels: Mapping[int, int]
    flood_counts: Mapping[int, int]
    total_area_pixels: int
    total_flood_points: int


@dataclass(frozen=True)
class QuantileInterval:
    lower_bound: float | None
    upper_bound: float | None
    lower_inclusive: bool
    upper_inclusive: bool
    class_number: int | None
    pixel_count: int


@dataclass(frozen=True)
class FloodAreaMetrics:
    total_reference_flood_pixels: int
    model_covered_flood_pixels: int
    high_very_high_flood_pixels: int
    model_coverage_ratio: float
    conditional_high_very_high_share: float | None
    overall_high_very_high_capture: float


@dataclass(frozen=True)
class QuantileResult:
    raster: RasterLayer
    boundaries: np.ndarray
    effective_classes: int
    intervals: tuple[QuantileInterval, ...]


@dataclass(frozen=True)
class BaselineResult:
    split: SpatialSplit  # A single shared split for both models.
    ahp: AHPResult
    frequency_ratios: Mapping[str, FRResult]
    ahp_index: RasterLayer
    fr_index: RasterLayer
    ahp_classes: QuantileResult
    fr_classes: QuantileResult
    metrics: Mapping[str, Mapping[str, float | int | str | None]]


def validate_pairwise_matrix(matrix, config=AHPConfig()):
    if (
        not np.isfinite(config.rtol)
        or not np.isfinite(config.atol)
        or config.rtol < 0
        or config.atol < 0
    ):
        raise ValueError("AHP tolerances must be finite and non-negative")
    a = np.asarray(matrix, dtype=float)
    if a.ndim != 2 or a.shape[0] != a.shape[1] or a.shape[0] == 0:
        raise ValueError("AHP matrix must be non-empty and square")
    if not np.isfinite(a).all() or (a <= 0).any():
        raise ValueError("AHP entries must be finite and positive")
    if not np.allclose(np.diag(a), 1, rtol=config.rtol, atol=config.atol):
        raise ValueError("AHP diagonal must equal one")
    with np.errstate(over="ignore", invalid="ignore"):
        reciprocal = a * a.T
    if not np.allclose(reciprocal, 1, rtol=config.rtol, atol=config.atol):
        raise ValueError("AHP matrix must be reciprocal: a_ij * a_ji = 1")
    return a.copy()


def principal_eigenvector(matrix, config=AHPConfig()):
    a = validate_pairwise_matrix(matrix, config)
    eigenvalues, vectors = np.linalg.eig(a)
    index = int(np.argmax(eigenvalues.real))
    value = eigenvalues[index]
    vector = vectors[:, index]
    if abs(value.imag) > config.atol or np.max(np.abs(vector.imag)) > config.atol:
        raise ValueError("A real principal eigenpair could not be resolved")
    weights = vector.real
    if weights.sum() < 0:
        weights = -weights
    if (weights <= 0).any() or not np.isfinite(weights).all():
        raise ValueError("Principal eigenvector must be positive")
    weights = weights / weights.sum()
    return weights, float(value.real)


def consistency_indices(lambda_max, n):
    if n not in SAATY_RI:
        raise ValueError("Documented Saaty RI is available only for n = 1..15")
    if not np.isfinite(lambda_max) or lambda_max < n - 1e-8:
        raise ValueError("Invalid principal eigenvalue")
    if n <= 2:
        return 0.0, 0.0
    ci = max(0.0, float((lambda_max - n) / (n - 1)))
    return ci, ci / SAATY_RI[n]


def compute_ahp(matrix, config=AHPConfig()):
    if not np.isfinite(config.cr_threshold) or not 0 < config.cr_threshold <= 0.1:
        raise ValueError("CR threshold must be positive and at most 0.1")
    weights, lambda_max = principal_eigenvector(matrix, config)
    ci, cr = consistency_indices(lambda_max, len(weights))
    return AHPResult(weights, lambda_max, ci, cr, bool(cr < config.cr_threshold))


def read_raster(path):
    with rasterio.open(path) as source:
        if source.count != 1 or source.crs is None:
            raise ValueError("Expected a single-band raster with a CRS")
        return RasterLayer(
            source.read(1, masked=True), source.crs, source.transform, source.nodata
        )


def check_raster_grids(layers):
    layers = list(layers)
    if not layers:
        raise ValueError("At least one factor raster is required")
    reference = layers[0]
    if reference.crs is None or reference.data.ndim != 2:
        raise ValueError("A raster must have a CRS and two dimensions")
    for layer in layers:
        affine = layer.transform
        coefficients = tuple(affine)[:6]
        determinant = affine.a * affine.e - affine.b * affine.d
        if (
            not np.isfinite(coefficients).all()
            or not np.isfinite(determinant)
            or determinant == 0
        ):
            raise ValueError("Raster transform must be finite and invertible")
        if layer.crs != reference.crs:
            raise ValueError("Raster CRS mismatch")
        if layer.data.shape != reference.data.shape:
            raise ValueError("Raster dimensions mismatch")
        if layer.resolution != reference.resolution:
            raise ValueError("Raster resolution mismatch")
        if layer.transform != reference.transform:
            raise ValueError("Raster transform mismatch")
    return reference


def common_valid_mask(layers):
    layers = list(layers)
    check_raster_grids(layers)
    return np.logical_and.reduce([layer.valid for layer in layers])


def reclassify_factor(layer, config):
    classes = np.asarray(config.classes)
    scores = np.asarray(config.scores, dtype=float)
    if (
        classes.ndim != 1
        or len(classes) == 0
        or classes.dtype.kind not in "iu"
        or len(set(classes.tolist())) != len(classes)
        or scores.shape != classes.shape
        or not np.isfinite(scores).all()
    ):
        raise ValueError("Factor classes must be unique integers with finite scores")
    valid = layer.valid
    result = np.zeros(layer.data.shape, dtype=np.int64)
    values = np.asarray(layer.data.data)
    if config.boundaries is None:
        if not np.isin(values[valid], classes).all():
            raise ValueError("Raster contains an undeclared factor class")
        result[valid] = values[valid].astype(np.int64)
    else:
        boundaries = np.asarray(config.boundaries, dtype=float)
        if (
            boundaries.ndim != 1
            or len(boundaries) != len(classes) - 1
            or not np.isfinite(boundaries).all()
            or not (np.diff(boundaries) > 0).all()
        ):
            raise ValueError("Factor boundaries must be finite and strictly increasing")
        result[valid] = classes[
            np.searchsorted(boundaries, values[valid], side="right")
        ]
    return RasterLayer(np.ma.array(result, mask=~valid), layer.crs, layer.transform)


def _binary_labels(labels):
    values = np.asarray(labels)
    if values.ndim != 1 or not np.isin(values, (0, 1)).all():
        raise ValueError("Labels must be a one-dimensional binary array")
    return values


def _pixels(pixels, shape):
    values = np.asarray(pixels)
    if values.ndim != 2 or values.shape[1] != 2 or values.dtype.kind not in "iu":
        raise ValueError("Pixels must be an Nx2 integer array")
    if (
        (values < 0).any()
        or (values[:, 0] >= shape[0]).any()
        or (values[:, 1] >= shape[1]).any()
    ):
        raise ValueError("Sample pixel is outside the raster")
    return values


def validate_split(split, block_ids, labels):
    blocks = np.asarray(block_ids)
    labels = _binary_labels(labels)
    if blocks.ndim != 1 or len(blocks) != len(labels):
        raise ValueError("Block IDs and labels must have equal lengths")
    if any(not isinstance(b, str) or not b.strip() for b in blocks):
        raise ValueError("Every point requires a non-empty string block_id")
    indices = np.concatenate((split.train_indices, split.test_indices))
    if indices.dtype.kind not in "iu" or not np.array_equal(
        np.sort(indices), np.arange(len(labels))
    ):
        raise ValueError("Split must partition all sample indices exactly once")
    if set(blocks[split.train_indices]) & set(blocks[split.test_indices]):
        raise ValueError("Spatial blocks must not overlap between train and test")
    for selected in (split.train_indices, split.test_indices):
        if set(labels[selected].tolist()) != {0, 1}:
            raise ValueError("Both train and test must contain both classes")


def spatial_block_split(block_ids, labels, config=SplitConfig()):
    """Exact group subset optimization; seed breaks ties, never divides blocks.

    State (test_point_count, presence_flags) records the presence of each label
    in test and train. Only these flags affect the feasibility of later choices.
    A bitset records selected groups without retaining a chain of DP histories.
    """
    blocks = np.asarray(block_ids)
    labels = _binary_labels(labels)
    if blocks.ndim != 1 or len(blocks) != len(labels):
        raise ValueError("Block IDs and labels must have equal lengths")
    if any(not isinstance(b, str) or not b.strip() for b in blocks):
        raise ValueError("Every point requires a non-empty string block_id")
    if not 0 < config.test_fraction < 1:
        raise ValueError("test_fraction must be between zero and one")
    if (
        not isinstance(config.max_states, int)
        or isinstance(config.max_states, bool)
        or config.max_states < 1
    ):
        raise ValueError("max_states must be a positive integer")
    groups, inverse, sizes = np.unique(blocks, return_inverse=True, return_counts=True)
    if len(groups) < 2:
        raise ValueError("Not enough spatial blocks for the requested split")
    presence = np.zeros(len(groups), dtype=np.uint8)
    np.bitwise_or.at(presence, inverse, np.where(labels == 0, 1, 2).astype(np.uint8))
    order = np.random.default_rng(config.seed).permutation(len(groups))
    states = {(0, 0): 0}
    for group in order:
        size, flags = int(sizes[group]), int(presence[group])
        next_states = {}
        for (count, seen), selected in states.items():
            next_states.setdefault((count, seen | (flags << 2)), selected)
            next_states.setdefault(
                (count + size, seen | flags), selected | (1 << int(group))
            )
            if len(next_states) > config.max_states:
                raise ValueError("Exact split exceeds max_states; no optimum returned")
        states = next_states
    feasible = [
        (count, selected) for (count, flags), selected in states.items() if flags == 15
    ]
    if not feasible:
        raise ValueError("Cannot form split with both classes in train and test")
    target = len(labels) * config.test_fraction
    _, selected = min(feasible, key=lambda item: abs(item[0] - target))
    test_groups = np.array([bool(selected & (1 << i)) for i in range(len(groups))])
    test = test_groups[inverse]
    split = SpatialSplit(np.flatnonzero(~test), np.flatnonzero(test))
    validate_split(split, blocks, labels)
    split.train_indices.setflags(write=False)
    split.test_indices.setflags(write=False)
    return split


def fit_frequency_ratio(layer, training, classes, valid_mask=None):
    """Fit counts / pixel-area shares using training data only.

    Classes of zero area have ratio None (undefined), never inf or a made-up
    weight. A present class with no training flood points has FR = 0.
    Invalid training points are rejected, rather than silently changing cohorts.
    """
    check_raster_grids((layer,))
    valid = layer.valid.copy()
    if valid_mask is not None:
        if np.shape(valid_mask) != valid.shape:
            raise ValueError("Area mask dimensions mismatch")
        valid &= np.asarray(valid_mask, dtype=bool)
    classes = tuple(classes)
    if (
        not classes
        or len(set(classes)) != len(classes)
        or any(not isinstance(c, (int, np.integer)) for c in classes)
    ):
        raise ValueError("Declare unique factor classes")
    values = np.asarray(layer.data.data)
    if not np.isin(values[valid], classes).all():
        raise ValueError("Raster contains an undeclared factor class")
    area = int(valid.sum())
    if area == 0:
        raise ValueError("No valid raster area")
    if not layer.crs.is_projected or layer.crs.linear_units.lower() not in (
        "metre",
        "meter",
    ):
        raise ValueError("FR areas require a projected metric grid")
    if (
        abs(
            layer.transform.a * layer.transform.e
            - layer.transform.b * layer.transform.d
        )
        == 0
    ):
        raise ValueError("Raster pixel area is zero")
    pixels = _pixels(training.pixels, values.shape)
    labels = _binary_labels(training.labels)
    if len(pixels) != len(labels):
        raise ValueError("Training pixels and labels must have equal lengths")
    if not valid[pixels[:, 0], pixels[:, 1]].all():
        raise ValueError("Training points intersect NoData or excluded area")
    flood = pixels[labels == 1]
    if len(flood) == 0:
        raise ValueError("No training flood points")
    flood_values = values[flood[:, 0], flood[:, 1]]
    area_counts = {int(c): int(np.count_nonzero(values[valid] == c)) for c in classes}
    flood_counts = {int(c): int(np.count_nonzero(flood_values == c)) for c in classes}
    ratios = {
        int(c): (flood_counts[c] / len(flood)) / (area_counts[c] / area)
        if area_counts[c]
        else None
        for c in classes
    }
    return FRResult(ratios, area_counts, flood_counts, area, len(flood))


def _mapped_values(layer, lookup, valid):
    result = np.zeros(layer.data.shape, dtype=float)
    for value in np.unique(layer.data.data[valid]):
        if (
            value not in lookup
            or lookup[value] is None
            or not np.isfinite(lookup[value])
        ):
            raise ValueError(f"No finite score for observed class {value}")
        result[valid & (layer.data.data == value)] = lookup[value]
    return result


def _index_layer(index, valid, reference, nodata):
    if not np.isfinite(index[valid]).all():
        raise ValueError("Index contains non-finite values")
    if nodata is not None and np.any(index[valid] == nodata):
        raise ValueError("Index nodata collides with a valid value")
    return RasterLayer(
        np.ma.array(index, mask=~valid), reference.crs, reference.transform, nodata
    )


def weighted_overlay(layers, weights, class_scores, nodata):
    reference = check_raster_grids(layers.values())
    valid = common_valid_mask(layers.values())
    names = list(layers)
    weights = np.asarray(weights, dtype=float)
    if (
        weights.shape != (len(names),)
        or not np.isfinite(weights).all()
        or (weights < 0).any()
        or not np.isclose(weights.sum(), 1)
        or set(class_scores) != set(names)
    ):
        raise ValueError("Expected one normalized non-negative weight per factor")
    index = np.zeros(reference.data.shape, dtype=float)
    for name, weight in zip(names, weights):
        index += weight * _mapped_values(layers[name], class_scores[name], valid)
    return _index_layer(index, valid, reference, nodata)


def sum_frequency_ratios(layers, fitted, nodata):
    reference = check_raster_grids(layers.values())
    valid = common_valid_mask(layers.values())
    if set(layers) != set(fitted):
        raise ValueError("FR tables must match factor names")
    index = np.zeros(reference.data.shape, dtype=float)
    for name, layer in layers.items():
        index += _mapped_values(layer, fitted[name].ratios, valid)
    return _index_layer(index, valid, reference, nodata)


def apply_quantile_intervals(layer, intervals, nodata=0):
    """Reconstruct classes from the serialized interval table without refitting."""
    valid = layer.valid
    values = layer.data.data
    assigned = np.zeros(values.shape, dtype=bool)
    data = np.full(values.shape, nodata, dtype=np.int32)
    for interval in intervals:
        row = asdict(interval) if isinstance(interval, QuantileInterval) else interval
        number = row["class_number"]
        if number is None:
            continue  # An empty training interval has no invented class label.
        if number not in range(1, 6):
            raise ValueError("Interval class_number must be in 1..5")
        selected = valid.copy()
        lower, upper = row["lower_bound"], row["upper_bound"]
        if lower is not None:
            selected &= values >= lower if row["lower_inclusive"] else values > lower
        if upper is not None:
            selected &= values <= upper if row["upper_inclusive"] else values < upper
        if np.any(assigned & selected):
            raise ValueError("Classification intervals overlap")
        data[selected] = number
        assigned |= selected
    if not np.array_equal(assigned, valid):
        raise ValueError("A valid value falls in an interval without a class")
    return RasterLayer(
        np.ma.array(data, mask=~valid), layer.crs, layer.transform, nodata
    )


def quantile_classify(layer, config=QuantileConfig()):
    if config.n_classes != 5 or config.nodata in range(1, 6):
        raise ValueError("Use five classes with nodata outside 1..5")
    valid = layer.valid
    values = layer.data.data[valid]
    if values.size == 0:
        raise ValueError("Cannot classify an empty valid area")
    if (
        not np.isfinite(config.nodata)
        or int(config.nodata) != config.nodata
        or not np.iinfo(np.int32).min <= config.nodata <= np.iinfo(np.int32).max
    ):
        raise ValueError("Class nodata must be representable as int32")
    quantiles = np.quantile(values, np.arange(1, 5) / 5, method=config.method)
    boundaries = np.unique(quantiles)
    boundaries = boundaries[boundaries < values.max()]
    raw_bins = np.searchsorted(boundaries, values, side="left")
    occupied = np.unique(raw_bins)
    effective = len(occupied)
    numbers = (
        np.rint(np.linspace(1, 5, effective)).astype(int) if effective > 1 else [3]
    )
    mapping = dict(zip(occupied.tolist(), map(int, numbers)))
    intervals = tuple(
        QuantileInterval(
            lower_bound=float(boundaries[i - 1]) if i else None,
            upper_bound=float(boundaries[i]) if i < len(boundaries) else None,
            lower_inclusive=False,
            upper_inclusive=i < len(boundaries),
            class_number=mapping.get(i),
            pixel_count=int(np.count_nonzero(raw_bins == i)),
        )
        for i in range(len(boundaries) + 1)
    )
    result = apply_quantile_intervals(layer, intervals, config.nodata)
    return QuantileResult(result, boundaries, effective, intervals)


def prepare_raster_output(layer, config=COGConfig()):
    """Encode once, identically for metrics, classification and COG publication."""
    check_raster_grids((layer,))
    if config.compression.upper() not in {"NONE", "DEFLATE", "LZW", "ZSTD"}:
        raise ValueError("COG compression must be lossless: NONE, DEFLATE, LZW or ZSTD")
    dtype = np.dtype(config.dtype or layer.data.dtype)
    if dtype.kind not in "iuf" or not rasterio.dtypes.check_dtype(dtype.name):
        raise ValueError("Unsupported COG dtype")
    valid, nodata = layer.valid, layer.nodata
    if not valid.all() and nodata is None:
        raise ValueError("Masked output requires an explicit nodata value")
    values = layer.data.data[valid]
    if dtype.kind in "iu":
        limits = np.iinfo(dtype)
        if (
            (values < limits.min).any()
            or (values > limits.max).any()
            or not np.equal(values, np.trunc(values)).all()
            or (
                nodata is not None
                and (
                    not np.isfinite(nodata)
                    or int(nodata) != nodata
                    or not limits.min <= nodata <= limits.max
                )
            )
        ):
            raise ValueError("Values or nodata cannot be represented by integer dtype")
    else:
        limits = np.finfo(dtype)
        if np.any(np.abs(values) > limits.max):
            raise ValueError("Values cannot be represented by float dtype")
        if nodata is not None and np.isfinite(nodata) and abs(nodata) > limits.max:
            raise ValueError("Nodata cannot be represented by float dtype")
    cast = np.zeros(layer.data.shape, dtype=dtype)
    cast[valid] = values.astype(dtype)
    if nodata is not None:
        nodata = np.asarray(nodata, dtype=dtype).item()
        if np.any(cast[valid] == nodata):
            raise ValueError("Nodata collides with a valid output value")
        cast[~valid] = nodata
    return RasterLayer(
        np.ma.array(cast, mask=~valid), layer.crs, layer.transform, nodata
    )


def export_cog(path, layer, config=COGConfig()):
    """Publish a complete local COG with atomic no-clobber hard-link creation.

    GDAL writes only into a private directory on the destination filesystem.
    os.link publishes the closed file and fails if the destination already exists.
    No overwrite fallback is used on filesystems lacking hard-link support.
    """
    if str(path).startswith("/vsi"):
        raise ValueError("Atomic COG export requires a local filesystem path")
    destination = Path(path).absolute()
    if destination.exists():
        raise FileExistsError("COG destination already exists")
    if (
        not isinstance(config.blocksize, int)
        or config.blocksize < 128
        or config.blocksize % 16
    ):
        raise ValueError("COG blocksize must be a multiple of 16, at least 128")
    encoded = prepare_raster_output(layer, config)
    profile = {
        "driver": "GTiff",
        "height": encoded.data.shape[0],
        "width": encoded.data.shape[1],
        "count": 1,
        "dtype": encoded.data.dtype.name,
        "crs": encoded.crs,
        "transform": encoded.transform,
        "nodata": encoded.nodata,
    }
    with tempfile.TemporaryDirectory(
        prefix=f".{destination.name}.", dir=destination.parent
    ) as temporary:
        staging = Path(temporary).resolve()
        if staging.parent != destination.parent.resolve():
            raise ValueError("Temporary export directory escaped destination parent")
        staged = staging / "payload.tif"
        with MemoryFile() as memory:
            with memory.open(**profile) as target:
                target.write(encoded.data.data, 1)
            with memory.open() as source:
                copy_raster(
                    source,
                    str(staged),
                    driver="COG",
                    COMPRESS=config.compression,
                    BLOCKSIZE=config.blocksize,
                    OVERVIEW_RESAMPLING=config.overview_resampling,
                )
        # GDAL handles are closed before publication. NTFS CreateHardLinkW and
        # POSIX link do not replace an existing directory entry, unlike replace().
        os.link(staged, destination)


def roc_auc(labels, scores):
    """Mann-Whitney AUC with average ranks for ties; no sklearn dependency."""
    labels = _binary_labels(labels)
    scores = np.asarray(scores, dtype=float)
    if scores.shape != labels.shape or not np.isfinite(scores).all():
        raise ValueError("AUC requires one finite score per label")
    positive = int(labels.sum())
    negative = len(labels) - positive
    if positive == 0 or negative == 0:
        raise ValueError("AUC requires both classes")
    order = np.argsort(scores, kind="stable")
    ranks = np.empty(len(scores), dtype=float)
    _, starts, counts = np.unique(scores[order], return_index=True, return_counts=True)
    for start, count in zip(starts, counts):
        ranks[order[start : start + count]] = start + (count + 1) / 2
    return float(
        (ranks[labels == 1].sum() - positive * (positive + 1) / 2)
        / (positive * negative)
    )


def flood_area_metrics(classes, flood_mask, evaluation_mask=None):
    """Separate reference-area capture from the conditional covered-area share."""
    layers = [classes, flood_mask]
    if evaluation_mask is not None:
        layers.append(evaluation_mask)
    check_raster_grids(layers)
    domain = flood_mask.valid.copy()
    if not np.isin(flood_mask.data.data[domain], (0, 1)).all():
        raise ValueError("Flood mask must contain binary classes")
    if evaluation_mask is not None:
        if not np.isin(evaluation_mask.data.data[evaluation_mask.valid], (0, 1)).all():
            raise ValueError("Evaluation mask must contain binary classes")
        domain &= evaluation_mask.valid & (evaluation_mask.data.data == 1)
    if not np.isin(classes.data.data[classes.valid], range(1, 6)).all():
        raise ValueError("Susceptibility classes must be in 1..5")
    reference = domain & (flood_mask.data.data == 1)
    total = int(np.count_nonzero(reference))
    if total == 0:
        raise ValueError("No reference flooded area in the evaluation domain")
    covered = reference & classes.valid
    covered_count = int(np.count_nonzero(covered))
    high_count = int(np.count_nonzero(covered & np.isin(classes.data.data, (4, 5))))
    return FloodAreaMetrics(
        total,
        covered_count,
        high_count,
        covered_count / total,
        high_count / covered_count if covered_count else None,
        high_count / total,
    )


def flood_high_class_share(classes, flood_mask):
    """Compatibility wrapper for the conditional share; not overall capture."""
    result = flood_area_metrics(classes, flood_mask)
    if result.conditional_high_very_high_share is None:
        raise ValueError("No model-covered flooded area for a conditional share")
    return result.conditional_high_very_high_share


def run_baselines(
    layers, samples, config, split=None, flood_mask=None, evaluation_mask=None
):
    if set(layers) != set(config.factors) or not layers:
        raise ValueError("Raster names must match configured factors")
    # Matrix row order is explicitly the factor order in configuration.
    classified = {
        name: reclassify_factor(layers[name], spec)
        for name, spec in config.factors.items()
    }
    reference = check_raster_grids(classified.values())
    common = common_valid_mask(classified.values())
    pixels = _pixels(samples.pixels, reference.data.shape)
    if len(pixels) != len(samples.labels):
        raise ValueError("Samples and labels must have equal lengths")
    if not common[pixels[:, 0], pixels[:, 1]].all():
        raise ValueError("Samples must lie in the common valid factor area")
    if split is None:
        split = spatial_block_split(samples.block_ids, samples.labels, config.split)
    validate_split(split, samples.block_ids, samples.labels)
    ahp = compute_ahp(config.pairwise_matrix, config.ahp)
    if not ahp.consistent:
        raise ValueError(f"AHP matrix is inconsistent: CR={ahp.cr:.6g}")
    scores = {
        name: dict(zip(spec.classes, spec.scores))
        for name, spec in config.factors.items()
    }
    ahp_index = weighted_overlay(classified, ahp.weights, scores, config.index_nodata)
    training = split.training_samples(samples)
    fitted = {
        name: fit_frequency_ratio(layer, training, config.factors[name].classes, common)
        for name, layer in classified.items()
    }
    fr_index = sum_frequency_ratios(classified, fitted, config.index_nodata)
    ahp_index = prepare_raster_output(ahp_index, config.index_cog)
    fr_index = prepare_raster_output(fr_index, config.index_cog)
    ahp_classes = quantile_classify(ahp_index, config.quantiles)
    fr_classes = quantile_classify(fr_index, config.quantiles)
    ahp_classes = replace(
        ahp_classes, raster=prepare_raster_output(ahp_classes.raster, config.class_cog)
    )
    fr_classes = replace(
        fr_classes, raster=prepare_raster_output(fr_classes.raster, config.class_cog)
    )
    test = pixels[split.test_indices]
    labels = np.asarray(samples.labels)[split.test_indices]
    metrics = {}
    for name, index, classes in (
        ("ahp", ahp_index, ahp_classes),
        ("fr", fr_index, fr_classes),
    ):
        metrics[name] = {
            "auc": roc_auc(labels, index.data.data[test[:, 0], test[:, 1]]),
            "effective_classes": classes.effective_classes,
            "output_dtype": index.data.dtype.name,
        }
        if flood_mask is not None:
            area = flood_area_metrics(classes.raster, flood_mask, evaluation_mask)
            metrics[name].update(asdict(area))
            metrics[name]["flood_high_class_share"] = (
                area.conditional_high_very_high_share
            )
    return BaselineResult(
        split, ahp, fitted, ahp_index, fr_index, ahp_classes, fr_classes, metrics
    )


def run_from_config(config_path):
    """Run only with caller-supplied factors, matrix and inventory."""
    config_path = Path(config_path).resolve()
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if (
        not isinstance(raw, dict)
        or not raw.get("factors")
        or raw.get("pairwise_matrix") is None
    ):
        raise ValueError("Supply approved TG-16 factors/matrix and TG-19 raster paths")
    base = config_path.parent

    def path(value):
        if not isinstance(value, (str, Path)) or not str(value).strip():
            raise ValueError(
                "Configuration requires a non-empty file or directory path"
            )
        return (base / value).resolve()

    factors = {
        name: FactorConfig(
            tuple(spec["classes"]),
            tuple(spec["scores"]),
            tuple(spec["boundaries"]) if spec.get("boundaries") is not None else None,
        )
        for name, spec in raw["factors"].items()
    }
    config = BaselineConfig(
        factors=factors,
        pairwise_matrix=np.asarray(raw["pairwise_matrix"], dtype=float),
        ahp=AHPConfig(**raw.get("ahp", {})),
        split=SplitConfig(**raw.get("split", {})),
        quantiles=QuantileConfig(**raw.get("quantiles", {})),
        index_nodata=raw.get("index_nodata", -9999.0),
        index_cog=COGConfig(
            **{"dtype": "float32", **raw["output"].get("index_cog", {})}
        ),
        class_cog=COGConfig(**{"dtype": "uint8", **raw["output"].get("class_cog", {})}),
    )
    layers = {
        name: read_raster(path(spec["path"])) for name, spec in raw["factors"].items()
    }
    reference = check_raster_grids(layers.values())
    inventory = raw["inventory"]
    with path(inventory["points"]).open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    xs, ys = transform_coordinates(
        inventory["crs"],
        reference.crs,
        [float(row[inventory["x_column"]]) for row in rows],
        [float(row[inventory["y_column"]]) for row in rows],
    )
    rr, cc = rasterio.transform.rowcol(reference.transform, xs, ys)
    samples = PointSamples(
        np.column_stack((rr, cc)).astype(np.int64),
        np.array([int(row[inventory["label_column"]]) for row in rows]),
        np.array([row[inventory["block_column"]] for row in rows]),
    )
    flood_mask = read_raster(path(inventory["mask"])) if inventory.get("mask") else None
    evaluation_mask = (
        read_raster(path(inventory["evaluation_mask"]))
        if inventory.get("evaluation_mask")
        else None
    )
    result = run_baselines(
        layers, samples, config, flood_mask=flood_mask, evaluation_mask=evaluation_mask
    )
    output = path(raw["output"]["directory"])
    # Do not overwrite existing model products or any source file.
    targets = [
        output / name
        for name in (
            "ahp_index.tif",
            "fr_index.tif",
            "ahp_classes.tif",
            "fr_classes.tif",
            "metadata.json",
            "split.csv",
        )
    ]
    if any(target.exists() for target in targets):
        raise FileExistsError("Output products already exist; choose a new directory")
    output.mkdir(parents=True, exist_ok=True)
    for name, layer, options in (
        ("ahp_index.tif", result.ahp_index, config.index_cog),
        ("fr_index.tif", result.fr_index, config.index_cog),
        (
            "ahp_classes.tif",
            result.ahp_classes.raster,
            config.class_cog,
        ),
        (
            "fr_classes.tif",
            result.fr_classes.raster,
            config.class_cog,
        ),
    ):
        export_cog(output / name, layer, options)
    train = set(result.split.train_indices.tolist())
    with (output / "split.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("source_row", "block_id", "label", "split"))
        writer.writerows(
            (i, block, int(samples.labels[i]), "train" if i in train else "test")
            for i, block in enumerate(samples.block_ids)
        )
    metadata = {
        "factor_order": list(factors),
        "ahp": {**asdict(result.ahp), "weights": result.ahp.weights.tolist()},
        "fr": {name: asdict(table) for name, table in result.frequency_ratios.items()},
        "split": asdict(config.split),
        "train_points": len(result.split.train_indices),
        "test_points": len(result.split.test_indices),
        "test_point_fraction": len(result.split.test_indices) / len(rows),
        "ahp_quantile_boundaries": result.ahp_classes.boundaries.tolist(),
        "fr_quantile_boundaries": result.fr_classes.boundaries.tolist(),
        "quantile_classification": {
            name: {
                "boundaries": classification.boundaries.tolist(),
                "effective_classes": classification.effective_classes,
                "intervals": [asdict(row) for row in classification.intervals],
            }
            for name, classification in (
                ("ahp", result.ahp_classes),
                ("fr", result.fr_classes),
            )
        },
        "output_dtypes": {
            "ahp_index": result.ahp_index.data.dtype.name,
            "fr_index": result.fr_index.data.dtype.name,
            "ahp_classes": result.ahp_classes.raster.data.dtype.name,
            "fr_classes": result.fr_classes.raster.data.dtype.name,
        },
        "evaluation_domain": (
            {"mask": str(path(inventory["evaluation_mask"]))}
            if evaluation_mask is not None
            else {"mask": None, "scope": "valid_reference_pixels"}
        ),
        "split_optimizer": "exact_group_dynamic_programming",
        "test_fraction_absolute_error": abs(
            len(result.split.test_indices) / len(rows) - config.split.test_fraction
        ),
        "metrics": result.metrics,
        "configuration_yaml": config_path.read_text(encoding="utf-8"),
        "qgis_visual_check": "pending",
    }
    (output / "metadata.json").write_text(
        json.dumps(metadata, indent=2, allow_nan=False), encoding="utf-8"
    )
    return result


def main():
    parser = argparse.ArgumentParser(description="TG-21 configurable AHP/FR baselines")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run_from_config(args.config)
    except (ValueError, KeyError, FileNotFoundError, FileExistsError) as error:
        parser.error(str(error))
    print(json.dumps(result.metrics, indent=2))


if __name__ == "__main__":
    main()
