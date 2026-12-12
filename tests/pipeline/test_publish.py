"""Review of PR #17, F3: outputs are published only after a successful write."""

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from pipeline.download import worldcover
from pipeline.publish import is_valid_raster, publishing, temp_path, write_raster

PROFILE = {
    "driver": "GTiff",
    "crs": "EPSG:4326",
    "transform": from_origin(69, 55, 0.01, 0.01),
    "width": 20,
    "height": 20,
    "count": 1,
    "dtype": "uint8",
    "nodata": 0,
}


def _valid(path, value=7):
    return write_raster(path, np.full((20, 20), value, "uint8"), PROFILE)


def test_write_raster_publishes_a_readable_file(tmp_path):
    out = _valid(tmp_path / "a.tif")
    assert is_valid_raster(out)
    assert not temp_path(out).exists()


def test_failed_write_keeps_the_previous_output(tmp_path):
    out = _valid(tmp_path / "a.tif", value=7)
    with pytest.raises(RuntimeError, match="disk full"):
        with publishing(out) as tmp:
            tmp.write_bytes(b"II*\x00 half a tiff")
            raise RuntimeError("disk full")
    with rasterio.open(out) as src:
        assert src.read(1)[0, 0] == 7
    assert not temp_path(out).exists()


def test_failed_check_is_not_published(tmp_path):
    out = tmp_path / "a.tif"
    with pytest.raises(RuntimeError, match="failed the check"):
        with publishing(out, check=is_valid_raster) as tmp:
            tmp.write_bytes(b"not a raster")
    assert not out.exists()


@pytest.mark.parametrize("content", [b"", b"II*\x00", b"garbage"])
def test_broken_files_are_not_valid(tmp_path, content):
    path = tmp_path / "x.tif"
    path.write_bytes(content)
    assert not is_valid_raster(path)


def test_truncated_file_is_not_valid(tmp_path):
    out = _valid(tmp_path / "a.tif")
    data = out.read_bytes()
    out.write_bytes(data[: len(data) // 2])
    assert not is_valid_raster(out)


def test_download_retries_after_a_broken_cached_file(tmp_path):
    tile = tmp_path / "N54E069.tif"
    write_raster(
        tile,
        np.full((30, 30), 50, "uint8"),
        {**PROFILE, "transform": from_origin(69, 57, 0.1, 0.1), "width": 30, "height": 30},
    )
    out = tmp_path / "city" / "worldcover.tif"
    out.parent.mkdir()
    out.write_bytes(b"II*\x00 left by an interrupted run")
    result = worldcover.fetch(
        (69.1, 54.6, 69.6, 55.2), out.parent, tmp_path, url_for=lambda n: str(tmp_path / f"{n}.tif")
    )
    with rasterio.open(result) as src:
        assert set(np.unique(src.read(1))) == {50}
