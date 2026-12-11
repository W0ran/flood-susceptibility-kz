"""Numerical contracts for diagnostic bit fields, spatial metrics and immutable output."""

import json
from io import BytesIO

import numpy as np
import pytest
import rasterio
from pyproj import CRS
from rasterio.io import MemoryFile
from rasterio.transform import Affine

from pipeline.grid import Grid
from pipeline.inventory import write_raster
from pipeline.inventory_diagnostic_analysis import select_controls, summarize_sar
from pipeline.inventory_diagnostics import bit_layers, export_image, save_json


def test_bit_fields_preserve_all_eleven_dates():
    values = np.array([[1, 1024, 2047, 0]], dtype=np.uint16)
    layers = bit_layers(values, 11)
    assert layers.shape == (11, 1, 4)
    np.testing.assert_array_equal(layers.sum(axis=0), [[1, 1, 11, 0]])
    assert layers[10, 0, 1] and not layers[0, 0, 1]
    with pytest.raises(ValueError):
        bit_layers(values, 16)


def test_db_drop_is_power_ratio_not_power_subtraction():
    reference = np.array([-15.0, -15.0, -19.0, -16.0, -14.0])
    event = np.array([-18.0, -17.0, -20.0, -19.0, -18.0])
    rule = (reference - event >= 3) & (event <= -18)
    power_reference = 10 ** (reference / 10)
    power_event = 10 ** (event / 10)
    # Algebraic equality at exactly 3 dB needs roundoff tolerance in the independently
    # evaluated power-domain identity. The production dB thresholds are unchanged.
    ratio = power_event / power_reference
    ratio_limit = 10 ** (-0.3)
    equivalent = ((ratio <= ratio_limit) | np.isclose(ratio, ratio_limit, rtol=1e-14, atol=0)) & (
        power_event <= 10 ** (-1.8)
    )
    np.testing.assert_array_equal(rule, [True, False, False, True, True])
    np.testing.assert_array_equal(rule, equivalent)
    assert 10 ** (-18 / 10) == pytest.approx(0.015848931924611134)
    assert 10 ** (3 / 10) == pytest.approx(1.9952623149688795)


def test_export_keeps_uint16_and_common_grid(tmp_path, monkeypatch):
    grid = Grid(CRS.from_epsg(32639), Affine(30, 0, 500010, 0, -30, 5200020), 3, 2)
    data = np.array([[1024, 2047, 1], [1, 2, 0]], dtype=np.uint16)
    with MemoryFile() as mem:
        with mem.open(**grid.profile("uint16", 65535)) as dst:
            dst.write(data, 1)
        payload = mem.read()

    class Image:
        def getDownloadURL(self, params):
            assert params["dimensions"] == [3, 2]
            assert params["crs_transform"] == list(grid.transform)[:6]
            assert "scale" not in params
            return "https://example.invalid/diagnostic"

    import pipeline.inventory_diagnostics as module

    monkeypatch.setattr(module, "urlopen", lambda *a, **kw: BytesIO(payload))
    inside = np.array([[True, True, True], [True, True, False]])
    path = tmp_path / "bits.tif"
    export_image(Image(), path, grid, inside, dtype="uint16", nodata=65535)
    with rasterio.open(path) as src:
        assert src.dtypes == ("uint16",) and src.nodata == 65535
        assert src.transform == grid.transform and src.crs == grid.crs
        np.testing.assert_array_equal(src.read(1), [[1024, 2047, 1], [1, 2, 65535]])
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        export_image(Image(), path, grid, inside, dtype="uint16", nodata=65535)
    assert path.read_bytes() == before


def test_single_scene_and_track_aggregation_math(tmp_path):
    grid = Grid(CRS.from_epsg(32639), Affine(30, 0, 500010, 0, -30, 5200020), 4, 2)
    pilot = tmp_path / "pilot"
    pilot.mkdir()
    folder = tmp_path / "diagnostic"
    folder.mkdir()
    mask = np.array([[1, 1, 1, 0], [0, 0, 0, 0]], dtype=np.uint8)
    write_raster(pilot / "flood_mask.tif", mask, grid)
    write_raster(pilot / "permanent_water.tif", np.zeros_like(mask), grid)
    flags = np.array([[1, 3, 2, 0], [0, 0, 0, 0]], dtype=np.uint16)
    profile = grid.profile("uint16", 65535)
    profile["count"] = 2
    with rasterio.open(folder / "sar_bits.tif", "w", **profile) as dst:
        dst.write(np.stack([flags, np.full(flags.shape, 3, dtype=np.uint16)]))
    save_json(
        folder / "sar_scenes.json",
        {
            "scenes": [
                {"index": 0, "track": "A57", "timestamp_ms": 1712803364000},
                {"index": 1, "track": "D108", "timestamp_ms": 1713840165000},
            ]
        },
    )
    result = summarize_sar(folder, pilot)
    assert result["union_matches_pilot02_exactly"]
    assert result["union_area_km2"] == pytest.approx(0.0027)
    assert result["maximum_single_scene_km2"] == pytest.approx(0.0018)
    assert result["single_scene_only_km2"] == pytest.approx(0.0018)
    assert result["two_or_more_tracks_km2"] == pytest.approx(0.0009)
    assert result["union_over_largest_scene"] == pytest.approx(1.5)
    assert result["candidate_detection_count"]["histogram"] == {"1": 2, "2": 1}


def test_control_selection_is_deterministic_and_stratified():
    group = np.zeros((8, 8), dtype=bool)
    group[1, 1] = True
    group[4:7, 4:7] = True
    inside = np.ones_like(group)
    inside[5, 5] = False
    groups = {"present": group, "empty": np.zeros_like(group)}
    first = select_controls(groups, inside, width=4)
    assert first == select_controls(groups, inside, width=4)
    site = first[0]
    assert site["qualifying_pixels_in_tile"] == 8
    assert group[site["row"], site["col"]] and inside[site["row"], site["col"]]
    assert first[1]["status"] == "no_qualifying_pixels"


def test_json_is_exclusive(tmp_path):
    path = tmp_path / "result.json"
    save_json(path, {"a": 1})
    with pytest.raises(FileExistsError):
        save_json(path, {"a": 2})
    assert json.loads(path.read_text()) == {"a": 1}
