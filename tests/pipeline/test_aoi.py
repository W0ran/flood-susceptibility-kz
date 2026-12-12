import json
import math

import geopandas as gpd
import pytest
from shapely.geometry import box

from pipeline.aoi import KINDS, all_aoi, aoi_bounds, city_aoi, write_aoi

CITIES = ("petropavl", "oral", "kulsary", "atyrau")


@pytest.fixture(scope="module")
def aoi(settings):
    return all_aoi(settings)


def test_two_areas_per_city(aoi):
    assert len(aoi) == 2 * len(CITIES)
    for city in CITIES:
        assert sorted(aoi[aoi.city == city].kind) == sorted(KINDS)


def test_crs_is_wgs84(aoi):
    assert aoi.crs.to_epsg() == 4326


def test_attributes(aoi):
    for column in ("city", "name_ru", "name_kk", "region", "rivers", "kind", "area_km2"):
        assert aoi[column].notna().all(), column
    assert (aoi.area_km2 > 0).all()


@pytest.mark.parametrize("city", CITIES)
def test_areas_are_nested(settings, city):
    frame = city_aoi(settings, city)
    analysis = frame[frame.kind == "analysis"].geometry.iloc[0]
    processing = frame[frame.kind == "processing"].geometry.iloc[0]
    urban = box(*settings.cities[city].urban_bbox)
    assert analysis.is_valid and processing.is_valid
    assert analysis.contains(urban)
    assert processing.contains(analysis)


@pytest.mark.parametrize("city", CITIES)
def test_analysis_area_matches_buffer(settings, city):
    # a rectangle buffered by r with rounded corners has area A + P*r + pi*r^2
    frame = city_aoi(settings, city)
    epsg = int(frame.utm_epsg.iloc[0])
    rect = gpd.GeoSeries([box(*settings.cities[city].urban_bbox)], crs=4326).to_crs(epsg)
    a, p = rect.area.iloc[0], rect.length.iloc[0]
    r = settings.analysis_buffer(settings.cities[city]) * 1000
    expected_km2 = (a + p * r + math.pi * r * r) / 1e6
    analysis = frame[frame.kind == "analysis"].to_crs(epsg)
    assert analysis.geometry.area.iloc[0] / 1e6 == pytest.approx(expected_km2, rel=0.01)
    assert analysis.area_km2.iloc[0] == pytest.approx(expected_km2, rel=0.01)


def test_bounds_for_downloads(settings):
    west, south, east, north = aoi_bounds(settings, "petropavl", "processing")
    uw, us, ue, un = settings.cities["petropavl"].urban_bbox
    assert west < uw and south < us and east > ue and north > un
    # 20 km is about 0.18 degrees of latitude
    assert un + 0.15 < north < un + 0.25


def test_bounds_bad_kind(settings):
    with pytest.raises(ValueError):
        aoi_bounds(settings, "oral", "city")


def test_write_files(settings, tmp_path):
    gpkg, geojson = write_aoi(settings, tmp_path)
    assert gpkg.exists() and geojson.exists()
    data = json.loads(geojson.read_text(encoding="utf-8"))
    assert len(data["features"]) == 2 * len(CITIES)


def test_committed_geojson_is_up_to_date(settings, tmp_path):
    from shapely.geometry import shape

    from pipeline.paths import AOI_DIR

    committed = json.loads((AOI_DIR / "aoi.geojson").read_text(encoding="utf-8"))["features"]
    _, fresh_path = write_aoi(settings, tmp_path)
    fresh = json.loads(fresh_path.read_text(encoding="utf-8"))["features"]
    hint = "data/aoi is outdated, run: python -m pipeline aoi --city all"
    assert len(committed) == len(fresh), hint
    for old, new in zip(committed, fresh, strict=True):
        assert old["properties"] == new["properties"], hint
        assert shape(old["geometry"]).equals_exact(shape(new["geometry"]), 1e-4), hint


def test_committed_geopackage_is_up_to_date(settings, tmp_path):
    # same check as for the GeoJSON, by content rather than checksum (review of PR #16)
    import geopandas as gpd

    from pipeline.paths import AOI_DIR

    hint = "data/aoi/aoi.gpkg is outdated, run: python -m pipeline aoi --city all"
    fresh_path, _ = write_aoi(settings, tmp_path)
    committed = gpd.read_file(AOI_DIR / "aoi.gpkg").set_index(["city", "kind"]).sort_index()
    fresh = gpd.read_file(fresh_path).set_index(["city", "kind"]).sort_index()
    assert committed.crs == fresh.crs, hint
    assert list(committed.index) == list(fresh.index), hint
    columns = [c for c in fresh.columns if c != "geometry"]
    assert committed[columns].equals(fresh[columns]), hint
    for key in fresh.index:
        assert committed.geometry[key].equals_exact(fresh.geometry[key], 1e-4), hint


def test_kulsary_reaches_the_river(settings):
    # the Zhem (Emba) is ~11 km from Kulsary, so its analysis area is wider
    frame = city_aoi(settings, "kulsary")
    assert frame[frame.kind == "analysis"].buffer_km.iloc[0] == 12
