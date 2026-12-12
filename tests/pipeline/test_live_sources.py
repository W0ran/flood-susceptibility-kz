"""Checks that the real data servers answer. Not run in CI (needs internet).

python -m pytest -m network
"""

import pytest

from pipeline.download import osm, worldcover
from pipeline.download.http import session

pytestmark = pytest.mark.network


def test_worldcover_tile_exists():
    r = session().head(worldcover.tile_url("N54E069"), timeout=30)
    assert r.status_code == 200


def test_copernicus_dem_tile_exists():
    name = "Copernicus_DSM_COG_10_N54_00_E069_00_DEM"
    url = f"https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com/{name}/{name}.tif"
    assert session().head(url, timeout=30).status_code == 200


def test_soilgrids_vrt_opens():
    import rasterio

    from pipeline.download.soilgrids import VRT_URL

    with rasterio.open(VRT_URL.format(prop="clay", depth="0-5cm")) as src:
        assert src.crs is not None


def test_overpass_answers_tiny_query():
    data = osm.query_overpass(osm.build_query((69.14, 54.86, 69.15, 54.87), timeout_s=60))
    assert "elements" in data


def test_terraclimate_opendap():
    from pipeline.download.climate import open_variable

    da = open_variable("ppt", (69.0, 54.8, 69.2, 55.0))
    assert da.sizes["lat"] > 0 and da.sizes["lon"] > 0
