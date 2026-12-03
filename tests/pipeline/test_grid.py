import pytest
from pyproj import Transformer

from pipeline.grid import grid_for_bbox, utm_epsg


@pytest.mark.parametrize(
    "city, epsg",
    [("petropavl", 32642), ("oral", 32639), ("kulsary", 32640), ("atyrau", 32639)],
)
def test_utm_zone_of_cities(settings, city, epsg):
    assert utm_epsg(*settings.cities[city].center) == epsg


def test_utm_southern_hemisphere():
    assert utm_epsg(18.4, -33.9) == 32734


def test_utm_out_of_range():
    with pytest.raises(ValueError):
        utm_epsg(10, 85)


def test_grid_is_snapped_and_covers_bbox(settings):
    city = settings.cities["petropavl"]
    grid = grid_for_bbox(city.urban_bbox, 30)
    left, bottom, right, top = grid.bounds
    for value in (left, bottom, right, top):
        assert value % 30 == pytest.approx(0, abs=1e-6)
    assert grid.resolution == 30
    to_utm = Transformer.from_crs(4326, grid.crs, always_xy=True)
    west, south, east, north = city.urban_bbox
    for lon, lat in [(west, south), (west, north), (east, south), (east, north)]:
        x, y = to_utm.transform(lon, lat)
        assert left <= x <= right and bottom <= y <= top


def test_grid_is_reproducible(settings):
    bbox = settings.cities["oral"].urban_bbox
    assert grid_for_bbox(bbox, 30) == grid_for_bbox(bbox, 30)


def test_grid_size_is_plausible(settings):
    # Petropavl urban bbox is roughly 21 km x 27 km
    grid = grid_for_bbox(settings.cities["petropavl"].urban_bbox, 30)
    assert 600 < grid.width < 900
    assert 800 < grid.height < 1000


def test_profile(settings):
    grid = grid_for_bbox(settings.cities["atyrau"].urban_bbox, 30)
    profile = grid.profile()
    assert profile["crs"].to_epsg() == 32639
    assert (profile["width"], profile["height"]) == (grid.width, grid.height)
    assert profile["nodata"] == -9999.0
