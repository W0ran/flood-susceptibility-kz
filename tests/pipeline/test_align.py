import numpy as np
import pytest
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin

from pipeline.align import align_raster, city_grid, resampling_for, run


def _write(path, data, west, north, res, crs="EPSG:4326", nodata=None):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=data.shape[1],
        height=data.shape[0],
        count=1,
        dtype=data.dtype,
        crs=crs,
        transform=from_origin(west, north, res, res),
        nodata=nodata,
    ) as dst:
        dst.write(data, 1)
    return path


@pytest.fixture(scope="module")
def grid(settings):
    return city_grid(settings, "kulsary")


def test_resampling_rules():
    assert resampling_for("worldcover") == Resampling.mode
    assert resampling_for("dem") == Resampling.bilinear
    assert resampling_for("soil_clay_0_5cm") == Resampling.bilinear


def test_city_grid(grid):
    assert grid.crs.to_epsg() == 32640
    assert grid.resolution == 30


def test_continuous_layer_is_aligned(tmp_path, grid):
    yy, _ = np.mgrid[0:400, 0:400]
    dem = (100 - yy * 0.1).astype("float32")  # smooth slope north to south
    src = _write(tmp_path / "dem.tif", dem, 53.6, 47.2, 0.002, nodata=-9999.0)
    out = align_raster(src, grid, tmp_path / "out" / "dem.tif")
    with rasterio.open(out) as a:
        assert a.crs == grid.crs and a.transform == grid.transform
        assert (a.width, a.height) == (grid.width, grid.height)
        data = a.read(1, masked=True)
        assert data.count() > 0.9 * data.size
        assert 59 < data.min() and data.max() < 101


def test_categorical_layer_keeps_classes(tmp_path, grid):
    rng = np.random.default_rng(0)
    classes = rng.choice(np.array([10, 30, 50, 80], dtype="uint8"), size=(800, 800))
    src = _write(tmp_path / "worldcover.tif", classes, 53.6, 47.2, 0.001, nodata=0)
    out = align_raster(src, grid, tmp_path / "out" / "worldcover.tif")
    with rasterio.open(out) as a:
        assert a.dtypes[0] == "uint8"
        values = set(np.unique(a.read(1))) - {0}
        assert values <= {10, 30, 50, 80}  # mode never invents a class


def test_all_layers_share_the_grid(settings, tmp_path):
    raw = tmp_path / "raw" / "petropavl"
    raw.mkdir(parents=True)
    _write(raw / "dem.tif", np.ones((100, 100), "float32"), 68.6, 55.3, 0.012)
    _write(raw / "worldcover.tif", np.full((100, 100), 40, "uint8"), 68.6, 55.3, 0.012, nodata=0)
    paths = run(settings, "petropavl", raw_root=tmp_path / "raw", interim_root=tmp_path / "out")
    profiles = []
    for p in paths:
        with rasterio.open(p) as a:
            profiles.append((a.crs, a.transform, a.width, a.height))
    assert len(set(profiles)) == 1


def test_run_without_downloads(settings, tmp_path):
    with pytest.raises(SystemExit, match="download"):
        run(settings, "oral", raw_root=tmp_path, interim_root=tmp_path / "o")


def test_cached_output_on_another_grid_is_realigned(settings, tmp_path, grid, capsys):
    # review of PR #17, F2: an output left from another AOI must not be reused
    raw = tmp_path / "raw" / "kulsary"
    raw.mkdir(parents=True)
    _write(raw / "dem.tif", np.ones((200, 200), "float32"), 53.6, 47.2, 0.004, nodata=-9999.0)
    stale = tmp_path / "out" / "kulsary" / "dem.tif"
    stale.parent.mkdir(parents=True)
    _write(stale, np.zeros((10, 10), "float32"), 53.6, 47.2, 0.01, nodata=-9999.0)
    [out] = run(settings, "kulsary", raw_root=tmp_path / "raw", interim_root=tmp_path / "out")
    with rasterio.open(out) as a:
        assert a.crs == grid.crs and a.transform == grid.transform
        assert (a.width, a.height) == (grid.width, grid.height)
    assert "not on the current grid" in capsys.readouterr().out


def test_cached_output_on_the_grid_is_reused(settings, tmp_path):
    raw = tmp_path / "raw" / "kulsary"
    raw.mkdir(parents=True)
    _write(raw / "dem.tif", np.ones((200, 200), "float32"), 53.6, 47.2, 0.004, nodata=-9999.0)
    kwargs = {"raw_root": tmp_path / "raw", "interim_root": tmp_path / "out"}
    [first] = run(settings, "kulsary", **kwargs)
    stamp = first.stat().st_mtime_ns
    [again] = run(settings, "kulsary", **kwargs)
    assert again.stat().st_mtime_ns == stamp
