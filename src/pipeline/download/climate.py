"""TerraClimate v1.1 monthly climate, ~4 km (Abatzoglou et al., 2026; CC BY 4.0).

CHIRPS cannot be used: it covers only 50 S - 50 N, and Petropavl (54.9 N) and
Oral (51.2 N) lie north of it. TerraClimate is global and also has snow water
equivalent (SWE), which matters for snowmelt floods.

Source: the official 1950-present aggregation on the University of Idaho THREDDS
server (TerraClimate v1.1, DOI 10.5281/zenodo.23961197, released 2026-11-14,
monthly, 1/30 degree, WGS 84). The older 1958-CurrentYear aggregation is no longer
served (empty DDS) and the reacchpna.org mirror fails TLS hostname checks, so both
were dropped. Values are stored as int32 with scale_factor 0.1; xarray decodes
them to mm. Checked 9.12.2026 for ppt and swe: units "mm", coverage to 2024-12.

Read over OPeNDAP, only the bbox is transferred. Layers written (mm):
  climate_ppt_annual   – mean annual precipitation, 1991-2020
  climate_swe_march    – mean March snow water equivalent, 1991-2020 (snow before melt)
  climate_swe_march_2024 – March 2024 snow water equivalent (the flood year)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from rasterio.transform import from_origin

from pipeline.publish import is_valid_raster, write_raster

VERSION = "TerraClimate v1.1 (1950-present), doi:10.5281/zenodo.23961197"
OPENDAP_URLS = (
    "http://thredds.northwestknowledge.net:8080/thredds/dodsC/"
    "agg_terraclimate_{var}_1950_CurrentYear_GLOBE.nc",
)
NORMAL = ("1991-01-01", "2020-12-31")
NORMAL_MONTHS = 30 * 12
NODATA = -9999.0


def open_variable(var: str, bbox, urls=OPENDAP_URLS):
    """Open one TerraClimate variable cropped to the bbox (lazy, via OPeNDAP)."""
    import xarray as xr

    west, south, east, north = bbox
    pad = 1 / 24  # one cell, so the bbox edges are covered
    last_error = None
    for url in urls:
        try:
            ds = xr.open_dataset(url.format(var=var), engine="netcdf4")
            da = ds[var]
            lat_desc = bool(da.lat[0] > da.lat[-1])
            lat_slice = (
                slice(north + pad, south - pad) if lat_desc else slice(south - pad, north + pad)
            )
            return da.sel(lon=slice(west - pad, east + pad), lat=lat_slice)
        except Exception as exc:  # try the next server
            last_error = exc
    raise RuntimeError(f"TerraClimate is not reachable: {last_error}")


def summarise(ppt, swe) -> dict[str, np.ndarray]:
    """Compute the layers from monthly DataArrays (dims: time, lat, lon)."""
    ppt_n = ppt.sel(time=slice(*NORMAL))
    swe_n = swe.sel(time=slice(*NORMAL))
    for name, da in (("ppt", ppt_n), ("swe", swe_n)):
        if da.sizes["time"] != NORMAL_MONTHS:
            raise RuntimeError(
                f"TerraClimate {name}: {da.sizes['time']} months in {NORMAL[0]}..{NORMAL[1]}, "
                f"expected {NORMAL_MONTHS}"
            )
    if swe.sel(time=slice("2024-03-01", "2024-03-31")).sizes["time"] != 1:
        raise RuntimeError("TerraClimate swe: March 2024 is missing")
    years = len(np.unique(ppt_n["time"].dt.year))
    return {
        "climate_ppt_annual": (ppt_n.sum("time", skipna=False) / years),
        "climate_swe_march": swe_n.where(swe_n["time"].dt.month == 3, drop=True).mean("time"),
        "climate_swe_march_2024": swe.sel(time=slice("2024-03-01", "2024-03-31")).mean("time"),
    }


def write_layer(da, out_path: Path) -> Path:
    """Save a 2-D (lat, lon) DataArray with a regular grid as GeoTIFF (north up)."""
    da = da.sortby("lat", ascending=False).sortby("lon")
    lats, lons = da["lat"].values, da["lon"].values
    res_x = float(np.mean(np.diff(lons)))
    res_y = float(np.mean(np.abs(np.diff(lats))))
    transform = from_origin(lons[0] - res_x / 2, lats[0] + res_y / 2, res_x, res_y)
    data = np.asarray(da.values, dtype="float32")
    data = np.where(np.isfinite(data), data, NODATA).astype("float32")
    profile = {
        "driver": "GTiff",
        "crs": "EPSG:4326",
        "transform": transform,
        "width": data.shape[1],
        "height": data.shape[0],
        "count": 1,
        "dtype": "float32",
        "nodata": NODATA,
        "compress": "deflate",
    }
    return write_raster(out_path, data, profile)


def fetch(
    bbox, out_dir: Path, tiles_dir: Path, *, force: bool = False, opener=open_variable
) -> list[Path]:
    names = ("climate_ppt_annual", "climate_swe_march", "climate_swe_march_2024")
    paths = [out_dir / f"{n}.tif" for n in names]
    if all(is_valid_raster(p) for p in paths) and not force:
        return paths
    layers = summarise(opener("ppt", bbox), opener("swe", bbox))
    return [write_layer(layers[n].load(), out_dir / f"{n}.tif") for n in names]
