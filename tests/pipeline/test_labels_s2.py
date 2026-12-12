"""Sentinel-2 candidate flood labels: per-date rules and the label combination."""

import numpy as np

from pipeline import labels_s2 as L


def test_water_needs_clear_sky_and_dark_nir():
    green = np.array([0.08, 0.08, 0.30, 0.08], "float32")
    nir = np.array([0.03, 0.03, 0.60, 0.03], "float32")  # third: snow, bright NIR
    swir = np.array([0.02, 0.02, 0.05, 0.02], "float32")
    scl = np.array([6, 9, 6, 6], "uint8")  # second is cloud
    green[3] = np.nan  # fourth: outside the swath
    clear, water = L.water_on_date(green, nir, swir, scl)
    assert clear.tolist() == [True, False, True, False]
    assert water.tolist() == [True, False, False, False]


def test_combine_classes():
    clear = np.array([3, 3, 1, 0, 3], "uint8")
    water = np.array([1, 0, 0, 0, 2], "uint8")
    permanent = np.array([False, False, False, False, True])
    labels = L.combine(clear, water, permanent)
    assert labels.tolist() == [L.FLOOD, L.DRY, L.UNKNOWN, L.UNKNOWN, L.UNKNOWN]


def test_reflectance_offset():
    r = L.reflectance(np.array([0, 1000, 2000], "uint16"))
    assert np.isnan(r[0]) and r[1] == 0 and np.isclose(r[2], 0.1)
