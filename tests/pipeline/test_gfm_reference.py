"""GFM reference interpretation: unknown/excluded areas are never negatives."""

import numpy as np
import pytest
from pyproj import CRS
from shapely.geometry import box

from pipeline.gfm_reference import native_tile_overlap, usable_gfm_labels


def test_gfm_masks_unknown_excluded_and_seasonal_reference_water():
    flood = np.array([1, 0, 0, 255, 0, 0, 0, 0, 1], dtype=np.uint8)
    exclusion = np.array([0, 0, 1, 0, 0, 0, 0, 255, 0], dtype=np.uint8)
    reference = np.array([0, 0, 0, 0, 1, 2, 0, 0, 0], dtype=np.uint8)
    likelihood = np.array([80, 10, 0, 255, 0, 0, 255, 0, 90], dtype=np.uint8)
    jrc = np.array([0, 0, 0, 0, 0, 0, 0, 0, 1], dtype=np.uint8)
    labels = usable_gfm_labels(
        flood, exclusion, reference, likelihood, domain=np.ones(9, dtype=bool), jrc_permanent=jrc
    )
    np.testing.assert_array_equal(labels, [1, 0, 255, 255, 255, 255, 255, 255, 255])


def test_gfm_domain_and_shape():
    a = np.array([[0, 1]], dtype=np.uint8)
    labels = usable_gfm_labels(
        a, np.zeros_like(a), np.zeros_like(a), np.array([[0, 70]]), domain=np.array([[True, False]])
    )
    np.testing.assert_array_equal(labels, [[0, 255]])
    with pytest.raises(ValueError):
        usable_gfm_labels(a, a, a, a, domain=np.ones((2, 2)))


def test_native_tile_intersection_rejects_world_spanning_bbox_false_hit():
    # This actual NA tile crosses the dateline, but its WGS84 bbox contains Oral.
    properties = {
        "proj:wkt2": CRS.from_proj4(
            "+proj=aeqd +lat_0=52 +lon_0=-97.5 +x_0=8264722.17686 "
            "+y_0=4867518.35323 +datum=WGS84 +units=m"
        ).to_wkt(),
        "proj:bbox": [3600000, 7800000, 3900000, 8100000],
    }
    assert native_tile_overlap(box(51.21, 51.13, 51.53, 51.38), properties) == 0
