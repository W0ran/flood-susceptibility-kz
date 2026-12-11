import geopandas as gpd
import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString

from pipeline import provenance
from pipeline.catalog import build_inventory, describe_dir, run


def _raster(path, value=5.0):
    data = np.full((10, 20), value, dtype="float32")
    data[0, 0] = -9999.0
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=20,
        height=10,
        count=1,
        dtype="float32",
        crs="EPSG:32642",
        transform=from_origin(0, 0, 30, 30),
        nodata=-9999.0,
    ) as dst:
        dst.write(data, 1)


def test_describe_dir(tmp_path):
    _raster(tmp_path / "dem.tif")
    gpd.GeoDataFrame({"a": [1]}, geometry=[LineString([(0, 0), (1, 1)])], crs=4326).to_file(
        tmp_path / "osm.gpkg", layer="rivers", driver="GPKG"
    )
    rows = {r["file"]: r for r in describe_dir(tmp_path)}
    dem = rows["dem.tif"]
    assert dem["cells"] == "20 × 10" and dem["resolution"] == "30 × 30 m"
    assert dem["valid_pct"] == 99.5 and dem["min"] == 5.0
    assert rows["osm.gpkg : rivers"]["cells"] == "1 features"


def test_inventory_lists_every_city(settings, tmp_path):
    (tmp_path / "raw" / "oral").mkdir(parents=True)
    _raster(tmp_path / "raw" / "oral" / "dem.tif")
    text = build_inventory(settings, tmp_path / "raw", tmp_path / "interim")
    for name in ("Petropavl", "Oral", "Kulsary", "Atyrau"):
        assert f"## {name}" in text
    assert "`dem.tif`" in text and "No files yet." in text


def test_run_writes_all_cities(settings, tmp_path):
    out = tmp_path / "inventory.md"
    run(settings, "oral", out_path=out)
    assert "## Petropavl" in out.read_text(encoding="utf-8")


def _geo(path, res_x, res_y, crs="EPSG:4326"):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=4,
        height=4,
        count=1,
        dtype="int16",
        crs=crs,
        transform=rasterio.Affine(res_x, 0, 69.0, 0, -res_y, 55.0),
    ) as dst:
        dst.write(np.ones((4, 4), "int16"), 1)


def test_non_square_pixels_report_both_axes(tmp_path):
    # review of PR #18, F1: Copernicus DEM north of 50° N has 1.5" x 1" pixels
    _geo(tmp_path / "dem.tif", 1.5 / 3600, 1 / 3600)
    [row] = describe_dir(tmp_path)
    assert row["resolution"] == "0.000416667 × 0.000277778°"


def test_unknown_crs_unit_is_not_called_metres(tmp_path):
    _geo(tmp_path / "x.tif", 2, 3, crs=None)
    [row] = describe_dir(tmp_path)
    assert row["resolution"] == "2 × 3 (unknown unit)"


def test_acquisition_date_comes_only_from_provenance(tmp_path):
    # review of PR #18, F5
    raw = tmp_path / "raw"
    raw.mkdir()
    _raster(raw / "dem.tif")
    _raster(raw / "worldcover.tif")
    provenance.record(raw, "dem", ["dem.tif"], version="GLO-30")
    rows = {r["file"]: r for r in describe_dir(raw)}
    assert rows["dem.tif"]["acquired"].endswith("Z")
    assert rows["worldcover.tif"]["acquired"] == "not recorded"


def test_aligned_layers_inherit_the_raw_acquisition_date(tmp_path):
    raw, interim = tmp_path / "raw", tmp_path / "interim"
    raw.mkdir()
    interim.mkdir()
    _raster(raw / "dem.tif")
    _raster(interim / "dem.tif")
    provenance.record(raw, "dem", ["dem.tif"])
    [row] = describe_dir(interim, provenance_dir=raw)
    assert row["acquired"] == provenance.load(raw)["dem"]["acquired_utc"]


def test_download_records_only_sources_that_wrote_files(settings, tmp_path, monkeypatch):
    from pipeline import download

    def writes(bbox, out_dir, tiles_dir, force=False):
        _raster(out_dir / "dem.tif")
        return out_dir / "dem.tif"

    def skips(bbox, out_dir, tiles_dir, force=False):
        return out_dir / "worldcover.tif"

    (tmp_path / "petropavl").mkdir(parents=True)
    monkeypatch.setattr(download, "fetcher", lambda s: writes if s == "dem" else skips)
    download.run(settings, "petropavl", sources=["dem", "worldcover"], root=tmp_path)
    record = provenance.load(tmp_path / "petropavl")
    assert set(record) == {"dem"} and record["dem"]["files"] == ["dem.tif"]
