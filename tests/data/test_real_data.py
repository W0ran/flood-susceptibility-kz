"""Checks of the real data on disk (TG-35 data part), run locally:

    python -m pytest -m data -v

Every test is skipped when its files are missing, so it is safe anywhere. The
results of a run are written into the test report for the pre-defense.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio

from pipeline.config import load_settings
from pipeline.grid import utm_epsg
from pipeline.paths import DATA_DIR, INTERIM_DIR, PROCESSED_DIR, RAW_DIR

pytestmark = pytest.mark.data

SETTINGS = load_settings()
MVP = [c for c, city in SETTINGS.cities.items() if getattr(city, "mvp", False)] or [
    "petropavl",
    "kulsary",
    "atyrau",
]
ALL = list(SETTINGS.cities)
WORLDCOVER = {0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100}
RANGES = {  # plausible physical ranges in the study areas
    "elevation": (-40, 400),
    "slope": (0, 90),
    "twi": (0, 35),
    "hand": (0, 200),
    "dist_stream": (0, 20000),
    "drainage_density": (0, 20),
    "clay_0_30cm": (0, 1000),
    "sand_0_30cm": (0, 1000),
    "precip_annual": (50, 1500),
    "swe_march": (0, 500),
}


def need(path: Path) -> Path:
    if not path.exists():
        pytest.skip(f"missing {path.relative_to(DATA_DIR)}")
    return path


def grid_of(path: Path):
    with rasterio.open(path) as src:
        return src.crs, src.transform, (src.height, src.width), src.res


def analysis_mask(city, profile_path):
    from pipeline.factors import analysis_mask as mask

    with rasterio.open(profile_path) as src:
        return mask(SETTINGS, city, src.profile)


@pytest.mark.parametrize("city", ALL)
def test_interim_layers_share_the_city_grid(city):
    folder = need(INTERIM_DIR / city)
    layers = sorted(folder.glob("*.tif"))
    assert len(layers) >= 14
    ref = grid_of(layers[0])
    assert ref[3] == (30.0, 30.0)
    assert ref[0].to_epsg() == utm_epsg(*SETTINGS.city(city).center)
    for path in layers[1:]:
        assert grid_of(path)[:3] == ref[:3], path.name


@pytest.mark.parametrize("city", MVP)
def test_factors_on_grid_complete_and_in_range(city):
    folder = need(PROCESSED_DIR / city / "factors")
    ref = grid_of(need(INTERIM_DIR / city / "dem.tif"))
    mask = analysis_mask(city, INTERIM_DIR / city / "dem.tif")
    for name, (lo, hi) in RANGES.items():
        path = folder / f"{name}.tif"
        assert path.exists(), name
        assert grid_of(path)[:3] == ref[:3], name
        with rasterio.open(path) as src:
            a = src.read(1, masked=True)
        inside = a[mask]
        valid = inside.count() / inside.size
        assert valid >= 0.85, f"{name}: only {valid:.0%} valid in the analysis area"
        assert lo <= float(inside.min()) and float(inside.max()) <= hi, name
    with rasterio.open(folder / "landcover.tif") as src:
        assert set(np.unique(src.read(1)).tolist()) <= WORLDCOVER


@pytest.mark.parametrize("city", MVP)
def test_vif_below_limit(city):
    path = need(PROCESSED_DIR / city / "factors" / "vif.csv")
    rows = [r.split(",") for r in path.read_text().splitlines()[1:]]
    high = [r[0] for r in rows if r[2] == "high"]
    assert not high, f"VIF > 10: {high}"


@pytest.mark.parametrize("city", MVP)
def test_labels_valid(city):
    folder = need(PROCESSED_DIR / city / "labels")
    paths = sorted(folder.glob("*_flood_2024.tif"))
    if not paths:
        pytest.skip("no labels yet")
    ref = grid_of(need(INTERIM_DIR / city / "dem.tif"))
    for path in paths:
        assert grid_of(path)[:3] == ref[:3], path.name
        with rasterio.open(path) as src:
            values, counts = np.unique(src.read(1), return_counts=True)
        found = dict(zip(values.tolist(), counts.tolist(), strict=True))
        assert set(found) <= {0, 1, 255}, path.name
        assert found.get(1, 0) > 1000, f"{path.name}: too few flood cells"
        assert found.get(0, 0) > found.get(1, 0), f"{path.name}: more flood than dry"
        meta = json.loads(path.with_suffix(".json").read_text())
        assert "ground truth" not in meta.get("note", "").lower().replace("not ground truth", "")


def test_raw_checksums():
    sums = need(DATA_DIR / "SHA256SUMS.txt")
    bad = []
    for line in sums.read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        path = DATA_DIR / name.lstrip("*")
        if not path.exists():
            bad.append(f"missing {name}")
            continue
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != digest:
            bad.append(name)
    assert not bad, bad[:10]


def test_imagery_checksums():
    sums = need(RAW_DIR / "SHA256SUMS_imagery.txt")
    bad = []
    for line in sums.read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        path = RAW_DIR / name.lstrip("*")
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != digest:
            bad.append(name)
    assert not bad, bad[:10]
