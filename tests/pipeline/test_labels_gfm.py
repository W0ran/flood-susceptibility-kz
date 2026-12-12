"""GFM candidate labels: per-scene eligibility and multi-scene combination."""

import numpy as np

from pipeline import labels_gfm as G


def test_scene_masks_follow_gfm_eligibility():
    flood = np.array([1, 0, 1, 255, 0], "uint8")
    excl = np.array([0, 0, 1, 0, 0], "uint8")
    ref = np.array([0, 0, 0, 0, 2], "uint8")  # last: seasonal reference water
    observed, flooded = G.scene_masks(flood, excl, ref)
    assert observed.tolist() == [True, True, False, False, False]
    assert flooded.tolist() == [True, False, False, False, False]


def test_combine_never_makes_unknown_dry():
    observed = np.array([3, 3, 1, 0], "uint8")
    flooded = np.array([1, 0, 0, 0], "uint8")
    assert G.combine(observed, flooded).tolist() == [G.FLOOD, G.DRY, G.UNKNOWN, G.UNKNOWN]
