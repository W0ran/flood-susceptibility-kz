"""Georeferencing, mask, integrity and filesystem trust boundary."""

import hashlib
from pathlib import Path

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio.shutil import copy as cog_copy
from rasterio.transform import from_origin
from src.api.config import Settings
from src.api.errors import APIError
from src.api.rasters import RasterStore


@pytest.fixture
def raster(tmp_path):
    raw, cog = tmp_path / "raw.tif", tmp_path / "cog.tif"
    affine = from_origin(400000, 5700000, 30, 30)
    with rasterio.open(
        raw,
        "w",
        driver="GTiff",
        width=2,
        height=2,
        count=1,
        dtype="float32",
        crs="EPSG:32642",
        transform=affine,
        nodata=-9999,
    ) as dst:
        dst.write(np.array([[0.2, 0.8], [-9999, 0.4]], dtype="float32"), 1)
    cog_copy(raw, cog, driver="COG", BLOCKSIZE=128)
    asset = {
        "uri": cog.as_uri(),
        "sha256": hashlib.sha256(cog.read_bytes()).hexdigest(),
        "size_bytes": cog.stat().st_size,
    }
    grid = {"crs": "EPSG:32642", "transform": list(affine)[:6], "shape": [2, 2]}
    store = RasterStore(Settings(raster_roots=[tmp_path], asset_cache_size=1))
    projector = Transformer.from_crs(32642, 4326, always_xy=True)
    return store, asset, grid, projector


@pytest.mark.parametrize(
    "x,y,expected", [(400015, 5699985, 0.2), (400045, 5699985, 0.8), (400045, 5699955, 0.4)]
)
def test_reproject_and_pixel(raster, x, y, expected):
    store, asset, grid, projector = raster
    value, _, _ = store.pixel(asset, grid, *projector.transform(x, y))
    assert value == pytest.approx(expected)
    assert len(store.cache) == 1


@pytest.mark.parametrize(
    "x,y,code", [(400015, 5699955, "nodata"), (400075, 5699985, "outside_coverage")]
)
def test_nodata_and_extent(raster, x, y, code):
    store, asset, grid, projector = raster
    with pytest.raises(APIError) as exc:
        store.pixel(asset, grid, *projector.transform(x, y))
    assert exc.value.code == code and exc.value.status == 404


def test_sha_and_size(raster):
    store, asset, _, _ = raster
    for changed in ({"sha256": "0" * 64}, {"size_bytes": 1}):
        with pytest.raises(APIError):
            store.verified_path({**asset, **changed})


def test_cache_detects_changed_bytes(raster):
    store, asset, _, _ = raster
    path = store.verified_path(asset)
    path.write_bytes(path.read_bytes() + b"corruption")
    with pytest.raises(APIError):
        store.verified_path(asset)


def test_wrong_grid(raster):
    store, asset, grid, projector = raster
    with pytest.raises(APIError) as exc:
        store.pixel(asset, {**grid, "crs": "EPSG:32643"}, *projector.transform(400015, 5699985))
    assert exc.value.status == 503


@pytest.mark.parametrize(
    "uri",
    [
        "https://example.com/x.tif",
        "http://169.254.169.254/x.tif",
        "s3://bucket/x.tif",
        "file://host/x.tif",
        "file:///etc/passwd",
        "file:///C:/x/../x.tif",
        "file:///x/%2e%2e/x.tif",
        "file:///x/%00.tif",
        "file:///x.tif?token=secret",
        "file:///x.tif#part",
        "file:///x%5c..%5cx.tif",
        "file:///missing.tif",
        "file:relative.tif",
        "file:////server/share/remote.tif",
    ],
)
def test_unsafe_uris(raster, uri):
    with pytest.raises(APIError):
        raster[0].path(uri)


def test_link_rejected(raster, monkeypatch):
    store, asset, _, _ = raster
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda p: p.name == "cog.tif" or original(p))
    with pytest.raises(APIError):
        store.path(asset["uri"])


def test_vrt_disguised_as_tiff(raster):
    store, asset, grid, projector = raster
    path = store.path(asset["uri"])
    content = b'<VRTDataset rasterXSize="2" rasterYSize="2"></VRTDataset>'
    path.write_bytes(content)
    changed = {**asset, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    with pytest.raises(APIError) as exc:
        store.pixel(changed, grid, *projector.transform(400015, 5699985))
    assert exc.value.code == "asset_unavailable"
