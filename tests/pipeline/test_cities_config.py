import copy

import pytest

from pipeline.config import ConfigError, check_bbox, load_settings

EXPECTED = {"petropavl", "oral", "kulsary", "atyrau"}


def test_study_cities(settings):
    assert set(settings.cities) == EXPECTED
    assert "astana" not in settings.cities


def test_mvp_cities(settings):
    # MVP on three cities; Oral follows in January (no Sentinel-1 images in spring 2024).
    assert [c.id for c in settings.cities.values() if c.mvp] == ["petropavl", "kulsary", "atyrau"]


@pytest.mark.parametrize("city", sorted(EXPECTED))
def test_city_is_in_kazakhstan(settings, city):
    west, south, east, north = settings.cities[city].urban_bbox
    # rough bounding box of Kazakhstan
    assert 46.0 <= west < east <= 88.0
    assert 40.0 <= south < north <= 56.0


@pytest.mark.parametrize("city", sorted(EXPECTED))
def test_names_in_three_languages(settings, city):
    assert set(settings.cities[city].name) >= {"en", "ru", "kk"}


def test_flood_windows_are_spring_2024(settings):
    for city in settings.cities.values():
        start, end = city.flood_window
        assert start.year == end.year == 2024
        assert 3 <= start.month <= end.month <= 6
    ref_start, ref_end = settings.reference_window
    assert ref_end < min(c.flood_window[0] for c in settings.cities.values())


def test_aliases_of_old_names(settings):
    # names used in the TG-18 DEM branch keep working
    assert settings.city("petropavlovsk").id == "petropavl"
    assert settings.city("Uralsk").id == "oral"


def test_unknown_city(settings):
    with pytest.raises(ConfigError, match="Unknown city"):
        settings.city("astana")


def test_grid_settings(settings):
    assert settings.resolution_m == 30
    assert settings.processing_buffer_km >= settings.analysis_buffer_km > 0


@pytest.mark.parametrize(
    "bbox",
    [
        [1, 2, 3],
        [10, 50, 5, 55],
        [10, 55, 20, 50],
        [0, 0, 200, 10],
        ["a", 1, 2, 3],
        [True, 1, 2, 3],
        [float("nan"), 1, 2, 3],
    ],
)
def test_bad_bbox(bbox):
    with pytest.raises(ConfigError):
        check_bbox(bbox)


def test_duplicate_alias_is_rejected(raw_config, write_config):
    data = copy.deepcopy(raw_config)
    data["cities"]["oral"]["aliases"] = ["petropavlovsk"]
    with pytest.raises(ConfigError, match="Duplicate"):
        load_settings(write_config(data))


def test_processing_buffer_smaller_than_analysis(raw_config, write_config):
    data = copy.deepcopy(raw_config)
    data["aoi"]["processing_buffer_km"] = 1
    with pytest.raises(ConfigError, match="processing_buffer_km"):
        load_settings(write_config(data))


def test_reversed_flood_window(raw_config, write_config):
    data = copy.deepcopy(raw_config)
    data["cities"]["kulsary"]["flood_window"] = ["2024-05-10", "2024-04-05"]
    with pytest.raises(ConfigError, match="start must be before end"):
        load_settings(write_config(data))


def test_city_buffer_cannot_exceed_processing(raw_config, write_config):
    data = copy.deepcopy(raw_config)
    data["cities"]["oral"]["analysis_buffer_km"] = 50
    with pytest.raises(ConfigError, match="oral"):
        load_settings(write_config(data))


NON_FINITE = [float("nan"), float("inf"), float("-inf")]


@pytest.mark.parametrize("value", NON_FINITE)
@pytest.mark.parametrize(
    ("section", "key"),
    [
        ("grid", "resolution_m"),
        ("aoi", "analysis_buffer_km"),
        ("aoi", "processing_buffer_km"),
    ],
)
def test_non_finite_numbers_are_rejected(raw_config, write_config, section, key, value):
    data = copy.deepcopy(raw_config)
    data[section][key] = value
    with pytest.raises(ConfigError, match=key):
        load_settings(write_config(data))


@pytest.mark.parametrize(
    ("section", "value"),
    [("grid", None), ("aoi", None), ("flood_event", []), ("cities", ["petropavl"])],
)
def test_section_must_be_a_mapping(raw_config, write_config, section, value):
    data = copy.deepcopy(raw_config)
    data[section] = value
    with pytest.raises(ConfigError, match=section):
        load_settings(write_config(data))
