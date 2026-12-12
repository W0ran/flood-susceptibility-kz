"""Load and validate config/cities.yaml."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from pipeline.paths import CONFIG_PATH

BBox = tuple[float, float, float, float]


class ConfigError(ValueError):
    """Raised when config/cities.yaml is invalid."""


def check_bbox(bbox) -> BBox:
    """Return bbox as a tuple (west, south, east, north) or raise ConfigError."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ConfigError("bbox must have 4 numbers: west, south, east, north")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in bbox):
        raise ConfigError("bbox values must be numbers")
    if not all(math.isfinite(v) for v in bbox):
        raise ConfigError("bbox must contain finite numbers")
    west, south, east, north = (float(v) for v in bbox)
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ConfigError("bbox coordinates are out of range or reversed")
    return west, south, east, north


def _check_window(window, name: str) -> tuple[date, date]:
    if not isinstance(window, (list, tuple)) or len(window) != 2:
        raise ConfigError(f"{name} must be [start, end]")
    try:
        start, end = (date.fromisoformat(str(v)) for v in window)
    except ValueError as exc:
        raise ConfigError(f"{name} must use YYYY-MM-DD dates") from exc
    if start >= end:
        raise ConfigError(f"{name}: start must be before end")
    return start, end


@dataclass(frozen=True)
class City:
    id: str
    name: dict[str, str]
    region: str
    rivers: list[str]
    urban_bbox: BBox
    flood_window: tuple[date, date]
    mvp: bool = False
    aliases: list[str] = field(default_factory=list)
    analysis_buffer_km: float | None = None  # overrides the shared value when set

    @property
    def center(self) -> tuple[float, float]:
        west, south, east, north = self.urban_bbox
        return (west + east) / 2, (south + north) / 2


@dataclass(frozen=True)
class Settings:
    resolution_m: float
    nodata: float
    analysis_buffer_km: float
    processing_buffer_km: float
    reference_window: tuple[date, date]
    cities: dict[str, City]

    def analysis_buffer(self, city: City) -> float:
        return city.analysis_buffer_km or self.analysis_buffer_km

    def city(self, name: str) -> City:
        """Find a city by id or alias, case-insensitive."""
        key = name.strip().lower()
        if key in self.cities:
            return self.cities[key]
        for city in self.cities.values():
            if key in (alias.lower() for alias in city.aliases):
                return city
        raise ConfigError(f"Unknown city: {name}. Available: {', '.join(self.cities)}")


def _positive(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{name} must be a positive number")
    if not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be a finite positive number")
    return float(value)


def _mapping(raw: dict, section: str) -> dict:
    value = raw[section]
    if not isinstance(value, dict):
        raise ConfigError(f"Section {section} must be a mapping")
    return value


def load_settings(path: Path = CONFIG_PATH) -> Settings:
    with open(path, encoding="utf-8") as file:
        raw = yaml.safe_load(file) or {}

    if not isinstance(raw, dict):
        raise ConfigError("Config must be a mapping")
    for section in ("grid", "aoi", "flood_event", "cities"):
        if section not in raw:
            raise ConfigError(f"Missing section: {section}")
    grid = _mapping(raw, "grid")
    aoi = _mapping(raw, "aoi")
    flood_event = _mapping(raw, "flood_event")
    raw_cities = _mapping(raw, "cities")

    analysis = _positive(aoi.get("analysis_buffer_km"), "aoi.analysis_buffer_km")
    processing = _positive(aoi.get("processing_buffer_km"), "aoi.processing_buffer_km")
    if processing < analysis:
        raise ConfigError("processing_buffer_km must be >= analysis_buffer_km")

    cities: dict[str, City] = {}
    names_seen: set[str] = set()
    for city_id, item in raw_cities.items():
        if not isinstance(item, dict):
            raise ConfigError(f"City {city_id} must be a mapping")
        for key in ("name", "region", "rivers", "urban_bbox", "flood_window"):
            if key not in item:
                raise ConfigError(f"City {city_id}: missing {key}")
        if not {"en", "ru", "kk"} <= set(item["name"]):
            raise ConfigError(f"City {city_id}: name needs en, ru and kk")
        aliases = [str(a).lower() for a in item.get("aliases") or []]
        for name in [city_id, *aliases]:
            if name in names_seen:
                raise ConfigError(f"Duplicate city id or alias: {name}")
            names_seen.add(name)
        cities[city_id] = City(
            id=city_id,
            name=dict(item["name"]),
            region=str(item["region"]),
            rivers=list(item["rivers"]),
            urban_bbox=check_bbox(item["urban_bbox"]),
            flood_window=_check_window(item["flood_window"], f"{city_id}.flood_window"),
            mvp=bool(item.get("mvp", False)),
            aliases=aliases,
            analysis_buffer_km=(
                _positive(item["analysis_buffer_km"], f"{city_id}.analysis_buffer_km")
                if "analysis_buffer_km" in item
                else None
            ),
        )
    if not cities:
        raise ConfigError("No cities configured")
    for city in cities.values():
        if (city.analysis_buffer_km or 0) > processing:
            raise ConfigError(f"{city.id}: analysis_buffer_km must be <= processing_buffer_km")

    return Settings(
        resolution_m=_positive(grid.get("resolution_m"), "grid.resolution_m"),
        nodata=float(grid.get("nodata", -9999.0)),
        analysis_buffer_km=analysis,
        processing_buffer_km=processing,
        reference_window=_check_window(flood_event.get("reference"), "reference"),
        cities=cities,
    )
