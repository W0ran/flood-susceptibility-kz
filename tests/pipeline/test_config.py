"""Canonical city configuration and compatibility with explicit historical inputs."""

from pathlib import Path

import pytest

from pipeline.config import ConfigError, load_settings
from pipeline.download_dem import CONFIG_PATH, get_city_bbox

CITIES = ("petropavl", "oral", "kulsary", "atyrau")


def test_all_cities_are_configured():
    settings = load_settings()
    assert tuple(settings.cities) == CITIES
    assert settings.city("petropavl").mvp
    assert "astana" not in settings.cities
    assert CONFIG_PATH == Path(__file__).resolve().parents[2] / "config/cities.yaml"


@pytest.mark.parametrize("city", CITIES)
def test_city_bbox(city):
    assert get_city_bbox(city) == load_settings().city(city).urban_bbox


@pytest.mark.parametrize("alias,canonical", [("petropavlovsk", "petropavl"), ("uralsk", "oral")])
def test_legacy_aliases_use_canonical_config(alias, canonical):
    assert get_city_bbox(alias) == get_city_bbox(canonical)


def test_astana_is_not_an_operational_city():
    with pytest.raises(ConfigError):
        get_city_bbox("astana")


def test_old_example_only_redirects_to_canonical_config():
    path = Path(__file__).resolve().parents[2] / "src/pipeline/config.example.yaml"
    import yaml

    assert set(yaml.safe_load(path.read_text())) == {"config"}
    for city in CITIES:
        assert get_city_bbox(city, path) == get_city_bbox(city)


def test_explicit_legacy_input_is_supported_with_warning(tmp_path):
    path = tmp_path / "legacy.yaml"
    path.write_text("cities:\n  custom:\n    bbox: [51, 47, 52, 48]\n")
    with pytest.warns(DeprecationWarning):
        assert get_city_bbox("custom", path) == (51, 47, 52, 48)


def test_legacy_sar_cli_delegates_without_earth_engine(monkeypatch):
    import sys

    from pipeline import flood_inventory, inventory

    calls = []
    monkeypatch.setattr(
        sys,
        "argv",
        ["flood_inventory", "--city", "petropavlovsk", "--project", "test", "--run-id", "new"],
    )
    monkeypatch.setattr(
        inventory,
        "run",
        lambda settings, city_id, **kwargs: calls.append(
            (city_id, settings.reference_window, kwargs)
        ),
    )
    flood_inventory.main()
    assert calls[0][0] == "petropavl"
    assert tuple(d.isoformat() for d in calls[0][1]) == ("2023-08-01", "2023-10-15")
    assert calls[0][2]["run_id"] == "new"
