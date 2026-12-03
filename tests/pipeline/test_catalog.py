import geopandas as gpd
import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString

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
    assert dem["cells"] == "20 × 10" and dem["resolution"] == "30 m"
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
