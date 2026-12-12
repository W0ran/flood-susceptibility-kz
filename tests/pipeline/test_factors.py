"""TG-19: factor rasters on a synthetic valley (no internet, no real data)."""

import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from pipeline import factors

pytest.importorskip("pysheds")

CELL = 30.0
CRS = "EPSG:32642"
H, W = 80, 60


def valley_dem():
    """V-shaped valley along the central column, sloping down to the south."""
    rows, cols = np.mgrid[0:H, 0:W]
    return (100.0 + 0.5 * np.abs(cols - W // 2) + 0.2 * (H - rows)).astype("float32")


def write(path, data, dtype="float32", nodata=-9999.0):
    profile = dict(
        driver="GTiff",
        height=H,
        width=W,
        count=1,
        dtype=dtype,
        crs=CRS,
        transform=from_origin(500000, 6100000, CELL, CELL),
        nodata=nodata,
    )
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data.astype(dtype), 1)


@pytest.fixture
def interim(tmp_path):
    d = tmp_path / "interim"
    d.mkdir()
    write(d / "dem.tif", valley_dem())
    write(d / "worldcover.tif", np.full((H, W), 30, "uint8"), "uint8", 0)
    for kind, base in (("clay", 200.0), ("sand", 400.0)):
        for i, (depth, _) in enumerate(factors.SOIL_DEPTHS):
            write(d / f"soil_{kind}_{depth}.tif", np.full((H, W), base + 10 * i))
    write(d / "climate_ppt_annual.tif", np.full((H, W), 300.0))
    write(d / "climate_swe_march.tif", np.full((H, W), 40.0))
    return d


def test_slope_of_plane():
    dem = np.tile(np.arange(10, dtype="float32") * CELL * np.tan(np.radians(10)), (10, 1))
    s = factors.slope_degrees(dem, CELL)
    assert np.allclose(s[2:-2, 2:-2], 10.0, atol=1e-3)


def test_twi_higher_with_more_area_and_flatter():
    acc = np.array([[0.0, 100.0]])
    slope = np.array([[5.0, 5.0]], dtype="float32")
    t = factors.twi(acc, slope, CELL)
    assert t[0, 1] > t[0, 0]
    flat = factors.twi(np.array([[10.0]]), np.array([[0.0]], dtype="float32"), CELL)
    assert np.isfinite(flat).all()


def test_distance_and_density():
    streams = np.zeros((50, 50), bool)
    streams[:, 25] = True
    d = factors.distance_to_stream(streams, CELL)
    assert d[0, 25] == 0 and d[0, 20] == pytest.approx(5 * CELL)
    dd = factors.drainage_density(streams, CELL, radius_m=300)
    # one channel through a 21-cell window: 21 * 30 m / (630 m)^2 = 1.59 km/km2
    assert dd[25, 25] == pytest.approx(21 * 0.03 / 0.63**2, rel=0.02)
    with pytest.raises(ValueError):
        factors.distance_to_stream(np.zeros((5, 5), bool), CELL)


def test_depth_weighted():
    parts = {"0_5cm": np.array([100.0]), "5_15cm": np.array([200.0]), "15_30cm": np.array([300.0])}
    assert factors.depth_weighted(parts)[0] == pytest.approx((500 + 2000 + 4500) / 30)


def test_vif_flags_collinear_columns():
    rng = np.random.default_rng(0)
    a = rng.normal(size=500)
    b = a + rng.normal(scale=0.01, size=500)
    c = rng.normal(size=500)
    const = np.ones(500)
    v = factors.vif(np.column_stack([a, b, c, const]), ["a", "b", "c", "k"])
    assert v["a"] > 10 and v["b"] > 10 and v["c"] < 2 and np.isnan(v["k"])


def test_compute_on_valley(interim):
    layers, profile, params = factors.compute(interim)
    assert set(factors.UNITS) == set(layers)
    for name, arr in layers.items():
        assert arr.shape == (H, W), name
    acc, hand = layers["flow_accumulation"], layers["hand"]
    # water collects in the valley bottom and leaves at the southern edge
    r, c = np.unravel_index(np.argmax(acc), acc.shape)
    assert c == W // 2 and r >= H - 2
    assert acc.max() >= 0.95 * H * W
    assert np.nanmin(hand) >= 0 and np.isfinite(hand).all()
    assert 0 <= params["hand_euclidean_fill_share"] <= 1
    assert np.nanmean(hand[:, W // 2]) < np.nanmean(hand[:, 5])
    assert layers["dist_stream"][:, W // 2].min() == 0
    assert layers["clay_0_30cm"][0, 0] == pytest.approx((5 * 200 + 10 * 210 + 15 * 220) / 30)
    assert params["stream_cells"] > 0


def test_write_factors(interim, tmp_path):
    layers, profile, _ = factors.compute(interim)
    out = tmp_path / "factors"
    factors.write_factors(out, layers, profile)
    with rasterio.open(out / "hand.tif") as src:
        assert src.crs.to_string() == CRS and src.res == (CELL, CELL) and src.nodata == -9999.0
    with rasterio.open(out / "landcover.tif") as src:
        assert src.dtypes[0] == "uint8" and src.nodata == 0
    json.dumps(factors.stats(layers["slope"]))
