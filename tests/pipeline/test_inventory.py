"""Mathematical/spatial contracts of the TG-20 common-pipeline adapter (offline)."""

import csv
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import numpy as np
import pytest
import rasterio
from pyproj import CRS
from rasterio.io import MemoryFile
from rasterio.transform import Affine
from shapely.geometry import box

from pipeline import inventory
from pipeline.flood_inventory import download_mask, generate_points, select_spaced_pixels
from pipeline.grid import Grid
from pipeline.inventory import (
    InventoryOptions,
    analysis_domain,
    summarize,
    validate_points,
    write_raster,
)
from pipeline.inventory_review import compare_masks


@pytest.fixture
def grid():
    return Grid(CRS.from_epsg(32639), Affine(30, 0, 560010, 0, -30, 5230020), 100, 100)


@pytest.fixture
def mask(grid):
    data = np.zeros((grid.height, grid.width), dtype=np.uint8)
    data[:, 50:] = 1
    data[:5, :] = 255
    return data


def test_grid_roundtrip_and_nodata(tmp_path, grid, mask):
    path = tmp_path / "mask.tif"
    write_raster(path, mask, grid)
    with rasterio.open(path) as src:
        assert src.crs == grid.crs
        assert src.transform == grid.transform
        assert (src.width, src.height) == (100, 100)
        assert src.nodata == 255 and src.dtypes == ("uint8",)
        np.testing.assert_array_equal(src.read(1), mask)
        assert int(src.read_masks(1).sum() / 255) == 9500


def test_raster_exclusive_write_preserves_original(tmp_path, grid, mask):
    path = tmp_path / "mask.tif"
    write_raster(path, mask, grid)
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        write_raster(path, np.zeros_like(mask), grid)
    assert path.read_bytes() == before


def test_parallel_raster_write(tmp_path, grid, mask):
    path = tmp_path / "mask.tif"

    def write():
        try:
            write_raster(path, mask, grid)
            return "written"
        except FileExistsError:
            return "exists"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: write(), range(2))) == ["exists", "written"]
    with rasterio.open(path) as src:
        np.testing.assert_array_equal(src.read(1), mask)


def test_sampling_csv_distance_blocks_labels_reproduction(tmp_path, grid, mask):
    raster = tmp_path / "mask.tif"
    points = tmp_path / "points.csv"
    write_raster(raster, mask, grid)
    options = InventoryOptions(target_per_class=30)
    counts = generate_points(raster, points, "atyrau", target=30)
    assert counts == {"0": 30, "1": 30}
    result = validate_points(raster, points, box(*grid.bounds), options)
    assert result["points"] == 60 and result["minimum_distance_m"] >= 120
    assert result["blocks"] > 1 and result["reproducible"]
    original = points.read_bytes()
    with pytest.raises(FileExistsError):
        generate_points(raster, points, "atyrau", target=30)
    assert points.read_bytes() == original


def test_sampling_custom_distance_resolution():
    data = np.zeros((50, 50), dtype=np.uint8)
    data[:, 25:] = 1
    result = select_spaced_pixels(data, 20, 7, min_distance=100, resolution=20)
    xy = np.asarray(result[0] + result[1]) * 20
    d = np.linalg.norm(xy[:, None, :] - xy[None, :, :], axis=2)
    np.fill_diagonal(d, np.inf)
    assert len(result[0]) == len(result[1]) == 20 and d.min() >= 100


def test_invalid_point_is_rejected(tmp_path, grid, mask):
    raster = tmp_path / "mask.tif"
    points = tmp_path / "points.csv"
    write_raster(raster, mask, grid)
    generate_points(raster, points, "atyrau", target=2)
    rows = list(csv.DictReader(points.open()))
    rows[0]["longitude"] = "0"
    with points.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match="outside analysis"):
        validate_points(raster, points, box(*grid.bounds), InventoryOptions(target_per_class=2))


@pytest.mark.parametrize(
    "city,alias",
    [
        ("petropavl", "petropavlovsk"),
        ("oral", "uralsk"),
        ("kulsary", "kulsary"),
        ("atyrau", "atyrau"),
    ],
)
def test_canonical_domains(settings, city, alias):
    from pipeline.align import city_grid

    grid = city_grid(settings, alias)
    frame, polygon, inside = analysis_domain(settings, alias, grid)
    assert frame.city.iloc[0] == city
    assert inside.sum() > 0 and inside.sum() < inside.size
    assert polygon.area > 0 and grid.resolution == 30


def test_statistics_do_not_count_outside_or_permanent_as_nonflood():
    data = np.array([[255, 1, 0], [255, 255, 255]], dtype=np.uint8)
    domain = np.array([[True, True, True], [True, False, False]])
    perm = np.array([[1, 0, 0], [0, 0, 0]], dtype=np.uint8)
    obs = np.array([[1, 1, 1], [0, 0, 0]], dtype=np.uint8)
    s = summarize(data, domain, perm, obs, 30)
    assert s["analysis_pixels"] == 4 and s["valid_pixels"] == 2
    assert s["unknown_pixels"] == 2 and s["permanent_water_pixels"] == 1
    assert s["unknown_non_permanent_pixels"] == 1
    assert s["flood_area_km2"] == pytest.approx(0.0009)
    assert s["valid_fraction"] == 0.5 and s["observation_support_fraction"] == 0.75


def test_comparison_only_common_valid():
    a = np.array([[1, 1, 0, 255], [1, 0, 1, 255]], dtype=np.uint8)
    b = np.array([[1, 0, 0, 1], [255, 1, 1, 255]], dtype=np.uint8)
    s = compare_masks(a, b)
    assert s["common_valid_pixels"] == 5
    assert s["both_flood_pixels"] == 2
    assert s["intersection_over_union"] == 0.5
    assert s["dice"] == pytest.approx(4 / 6)
    assert s["label_agreement"] == 0.6
    domain = np.zeros(a.shape, dtype=bool)
    domain[0, 0] = True
    assert compare_masks(a, b, domain)["intersection_over_union"] == 1


def test_comparison_empty_common():
    assert compare_masks(np.array([[255]]), np.array([[1]]))["dice"] is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"minimum_distance_m": float("nan")},
        {"block_size_m": 0},
        {"water_threshold_db": float("inf")},
        {"target_per_class": 0},
        {"method": "s2"},
        {"allowed_tracks": (("ASCENDING", 200),)},
    ],
)
def test_invalid_options(kwargs):
    with pytest.raises(ValueError):
        InventoryOptions(**kwargs)


def test_download_exact_grid_and_exclusive(tmp_path, grid, mask, monkeypatch):
    with MemoryFile() as memory:
        with memory.open(**grid.profile("uint8", 255)) as dst:
            dst.write(mask, 1)
        payload = memory.read()

    class Image:
        def getDownloadURL(self, params):
            assert params["crs_transform"] == list(grid.transform)[:6]
            assert params["dimensions"][1] == 100
            assert "scale" not in params and "region" not in params
            return "https://example.invalid/test"

    from io import BytesIO

    import pipeline.flood_inventory as module

    monkeypatch.setattr(module, "urlopen", lambda *a, **kw: BytesIO(payload))
    path = tmp_path / "mask.tif"
    download_mask(Image(), None, "EPSG:32639", path, grid=grid)
    with rasterio.open(path) as src:
        np.testing.assert_array_equal(src.read(1), mask)
    with pytest.raises(FileExistsError):
        download_mask(Image(), None, "EPSG:32639", path, grid=grid)
    with pytest.raises(ValueError, match="different raster grid"):
        download_mask(
            Image(), None, "EPSG:32639", tmp_path / "bad.tif", grid=replace(grid, width=101)
        )


def test_adapter_uses_settings_and_never_overwrites(tmp_path, settings, grid, mask, monkeypatch):
    from pipeline.aoi import city_aoi

    frame = city_aoi(settings, "atyrau")
    frame = frame[frame.kind == "analysis"]
    inside = np.ones(mask.shape, dtype=bool)
    inside[:5, :] = False
    monkeypatch.setattr(inventory, "city_grid", lambda *a: grid)
    monkeypatch.setattr(inventory, "analysis_domain", lambda *a: (frame, box(*grid.bounds), inside))
    monkeypatch.setattr(inventory.ee, "Initialize", lambda **kw: None)
    monkeypatch.setattr(inventory.ee, "Geometry", lambda *a, **kw: None)

    def build(region, crs, **kw):
        assert kw["reference_window"] == ("2023-08-01", "2023-10-15")
        assert kw["event_window"] == ("2024-04-10", "2024-05-20")
        assert kw["crs_transform"] == list(grid.transform)[:6]
        assert kw["clip_to_region"] is False
        assert kw["allowed_tracks"] == (("ASCENDING", 57),)
        return None, []

    monkeypatch.setattr(inventory, "build_flood_mask", build)

    def download(image, region, crs, path, *, grid):
        profile = grid.profile("uint8", 255)
        profile["count"] = 3
        with rasterio.open(path, "w", **profile) as dst:
            dst.write(np.stack([mask, np.zeros_like(mask), np.ones_like(mask)]))

    monkeypatch.setattr(inventory, "download_mask", download)
    options = InventoryOptions(target_per_class=5, allowed_tracks=(("ASCENDING", 57),))
    folder = inventory.run(
        settings, "atyrau", project="test", run_id="pilot", options=options, output_root=tmp_path
    )
    import json

    m = json.loads((folder / "metadata.json").read_text())
    assert m["point_counts"] == {"0": 5, "1": 5}
    assert m["statistics"]["analysis_pixels"] == 9500
    assert m["grid"]["nodata"] == 255 and m["external_validation"].startswith("pending")
    before = (folder / "flood_mask.tif").read_bytes()
    monkeypatch.setattr(
        inventory.ee, "Initialize", lambda **kw: pytest.fail("no network on collision")
    )
    with pytest.raises(FileExistsError):
        inventory.run(
            settings,
            "atyrau",
            project="test",
            run_id="pilot",
            options=options,
            output_root=tmp_path,
        )
    assert (folder / "flood_mask.tif").read_bytes() == before
    with pytest.raises(ValueError, match="force"):
        inventory.run(settings, "atyrau", force=True)


def test_inventory_step_is_implemented():
    from pipeline.__main__ import load_step

    assert load_step("inventory") is inventory.run


def test_unknown_with_support_is_not_silently_lost():
    data = np.array([[255, 255, 0]], dtype=np.uint8)
    domain = np.ones(data.shape, dtype=bool)
    stats = summarize(data, domain, np.array([[1, 0, 0]]), np.ones(data.shape), 30)
    assert stats["unknown_pixels"] == 2
    assert stats["permanent_water_pixels"] == 1
    assert stats["unknown_non_permanent_pixels"] == 1
    assert stats["unknown_observed_non_permanent_pixels"] == 1
    assert stats["unknown_unobserved_non_permanent_pixels"] == 0


def test_review_assets_and_read_only_sources(tmp_path, grid, mask):
    import json
    import xml.etree.ElementTree as ET

    import geopandas as gpd

    from pipeline.inventory_review import review

    folder = tmp_path / "pilot"
    folder.mkdir()
    write_raster(folder / "flood_mask.tif", mask, grid)
    old_sar, old_optical = tmp_path / "old_sar.tif", tmp_path / "old_optical.tif"
    write_raster(old_sar, mask, grid)
    optical = mask.copy()
    optical[:, 50:75] = 0
    write_raster(old_optical, optical, grid)
    originals = [p.read_bytes() for p in (old_sar, old_optical)]
    generate_points(folder / "flood_mask.tif", folder / "training_points.csv", "atyrau", target=5)
    gpd.GeoDataFrame({"kind": ["analysis"]}, geometry=[box(*grid.bounds)], crs=grid.crs).to_crs(
        4326
    ).to_file(folder / "analysis_aoi.geojson", driver="GeoJSON")
    (folder / "metadata.json").write_text(json.dumps({"options": {"block_size_m": 1000}}))
    stats = review(folder, old_sar, old_optical)
    assert stats["new_sar_vs_old_sar"]["intersection_over_union"] == 1
    assert stats["new_sar_vs_old_optical"]["intersection_over_union"] == 0.5
    assert [p.read_bytes() for p in (old_sar, old_optical)] == originals
    assert (folder / "preview.png").read_bytes().startswith(b"\x89PNG")
    project = ET.parse(folder / "pilot_review.qgs").getroot()
    assert project.find("projectCrs/spatialrefsys/authid").text == "EPSG:32639"
    assert {x.text for x in project.findall("projectlayers/maplayer/datasource")} == {
        "./flood_mask.tif",
        "./training_points.geojson",
    }
    blocks = gpd.read_file(folder / "spatial_blocks.geojson").to_crs(grid.crs)
    np.testing.assert_allclose(blocks.geometry.area, 1e6, atol=0.01)
    with pytest.raises(FileExistsError):
        review(folder, old_sar, old_optical)


def test_sar_detector_math_and_parameterized_thresholds():
    from pipeline.flood_inventory import make_detector

    class Image:
        def __init__(self, data):
            self.data = np.asarray(data)

        def subtract(self, other):
            return Image(self.data - other.data)

        def gte(self, value):
            return Image(self.data >= value)

        def lte(self, value):
            return Image(self.data <= value)

        def And(self, other):
            return Image(self.data & other.data)

        def rename(self, name):
            return self

        def toByte(self):
            return Image(self.data.astype(np.uint8))

    reference = Image([-15, -15, -19, -16, -14])
    event = Image([-18, -17, -20, -19, -18])
    np.testing.assert_array_equal(make_detector(reference)(event).data, [1, 0, 0, 1, 1])
    np.testing.assert_array_equal(make_detector(reference, 3, -19)(event).data, [0, 0, 0, 1, 0])
