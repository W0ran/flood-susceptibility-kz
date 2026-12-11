"""Conservative interpretation helpers for Sentinel-1-derived GFM reference products."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
from shapely.geometry import box


def native_tile_overlap(aoi_wgs84, properties):
    """Avoid false dateline bbox matches by intersecting in the product's native CRS."""
    projected = gpd.GeoSeries([aoi_wgs84], crs=4326).to_crs(properties["proj:wkt2"]).iloc[0]
    return projected.intersection(box(*properties["proj:bbox"])).area / projected.area


def usable_gfm_labels(flood, exclusion, reference_water, likelihood, *, domain, jrc_permanent=None):
    """Return diagnostic GFM-derived labels, never ground truth or approved training labels.

    Reference water codes 1 and 2 (permanent/seasonal) are excluded. Missing
    likelihood, no observations, excluded pixels and unknown reference codes
    remain 255. A project confidence cutoff requires separate scientific approval.
    """
    arrays = [np.asarray(a) for a in (flood, exclusion, reference_water, likelihood, domain)]
    if any(a.shape != arrays[0].shape for a in arrays):
        raise ValueError("GFM layers and evaluation domain must have the same grid/shape")
    flood, exclusion, reference_water, likelihood, domain = arrays
    eligible = (
        domain.astype(bool)
        & np.isin(flood, [0, 1])
        & (exclusion == 0)
        & (reference_water == 0)
        & (likelihood >= 0)
        & (likelihood <= 100)
    )
    if jrc_permanent is not None:
        jrc = np.asarray(jrc_permanent)
        if jrc.shape != flood.shape:
            raise ValueError("JRC mask must share the GFM evaluation grid")
        eligible &= jrc == 0
    labels = np.full(flood.shape, 255, dtype=np.uint8)
    labels[eligible] = flood[eligible].astype(np.uint8)
    return labels
