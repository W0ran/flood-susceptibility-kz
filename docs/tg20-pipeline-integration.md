# TG-20 integration with the shared pipeline

TG-20 integration builds on the original flood inventory implementation (commit `24c37ee`) and the updated shared GIS pipeline from PRs #15–18 (`cd75860`).

The shared pipeline was integrated locally through merge commit `abfcd77`. The four previously preserved TG-20 development commits were transferred onto this updated base.

Local verification completed successfully: 184 tests passed, 5 network tests deselected. Ruff, formatting, dependency and Git checks passed.

Scientific acceptance of the flood inventory remains pending independent validation and agreement on the optical reference and spatial evaluation protocol.
## Interface and configuration

`pipeline.inventory.run(settings, city_id, ...)` reuses `Settings.city`, aliases,
`city_aoi` and `align.city_grid`. Canonical IDs are `petropavl`, `oral`, `kulsary`
and `atyrau`; old aliases `petropavlovsk` and `uralsk` resolve through Settings.
The common grid covers the processing AOI. Classification and sampling are
restricted to the analysis AOI, rasterized locally using pixel centers.
Dates come from `config/cities.yaml`: shared `flood_event.reference` and each
city's `flood_window`. Every interval is `[start, end)`, with an exclusive end.

Detector/sampling options come from `config/inventory.yaml` or
`--inventory-config <path>`. The original SAR defaults are unchanged:

- Sentinel-1 GRD IW, 10 m product, VH polarization;
- compare only the same pass direction and relative orbit;
- reproject to the exact output grid before a one-pixel-radius focal median;
- reference = median of reference observations, requiring at least two valid
  reference images at each pixel;
- candidate = `(reference_VH - event_VH >= 3 dB) AND (event_VH <= -18 dB)`;
- union of detections over event observations and compatible tracks;
- exclude JRC GSW 1.4 `seasonality == 12` permanent water.

This preserves the existing algorithm, including its limitations. There is no
new slope/factor computation or threshold tuning. SAR source-scene IDs,
acquisition timestamps and track counts are recorded in metadata.

Masks use `uint8`: 0 = classified non-flood, 1 = flood candidate, 255 = NoData.
Permanent water is NoData, never a training negative. Outside the analysis AOI
is always NoData, including the processing buffer. No bilinear interpolation is
used: categorical sampling/reprojection uses nearest neighbor. EE download
parameters specify CRS, all six affine coefficients, width and height; the
returned grid is checked before writing. A categorical mask must not be passed
to the general continuous-factor `align_raster` default.

SAR is not clipped in EE: applying one local analysis mask avoids disagreements
between EE and Rasterio polygon-edge rasterization. `observations.tif` contains
raw downloaded diagnostic bands and can contain values outside analysis AOI;
**only `flood_mask.tif` is the inventory mask used for sampling**.

Sentinel-2 reuses `flood_optical.build_optical_mask`. Its existing MNDWI/NDVI,
daily-mosaic, component-size and JRC rules are retained. The adapter requires
explicitly approved `optical_reference_groups`; it does not silently replace the
legacy reference policy with the SAR summer reference. Each group contains
`[start, exclusive_end]` intervals, merged within the group; dry reference groups
are combined with AND. Northern-city optical policy is still pending.

## Execution

Install requirements in an isolated environment. After `pip install -e .`, run:

```powershell
.\.venv\Scripts\python.exe -m pipeline inventory --city atyrau `
  --project extended-inn-423320-f9 --run-id atyrau-s1-NEW_UNIQUE_ID
```

Alternatively set `$env:PYTHONPATH = 'src'` in the shell. Existing Earth Engine
credentials are reused; no credentials are stored in the repository.
The currently approved pilot configuration is:

| Setting | Atyrau |
|---|---|
| Reference | 2023-08-01 through 2023-10-15 exclusive |
| Event | 2024-04-10 through 2024-05-20 exclusive |
| Urban WGS84 bbox | 51.70, 47.01, 52.09, 47.23 |
| Analysis / processing buffers | 5 / 20 km |
| Grid | EPSG:32639, 30 m, 2348 columns x 2176 rows |
| Affine coefficients | 30, 0, 532860, 0, -30, 5251620 |
| Allowed tracks | ascending 57, ascending 130, descending 108 |
| Sampling target | 200 flood and 200 non-flood |
| Separation / blocks / seed | 120 m / 1000 m / 42 |

Do not run the other cities until their AOIs and optical reference policies are
approved. The inventory CLI intentionally refuses `--city all`.

## Outputs and no-overwrite contract

Each run reserves a new directory atomically with exclusive `mkdir`:
`data/processed/<canonical_city>/inventory/<run-id>/`.
A repeated run ID, pre-existing directory or `--force` is rejected. Raster and
CSV creation also uses exclusive file creation. No old result is used as a write
target. A failure leaves an `incomplete` failure record and any diagnostics for
inspection; retry with a new run ID. There is no claim that an interrupted run
is an accepted inventory.

- `flood_mask.tif`: analysis-only categorical mask on the shared processing grid;
- `training_points.csv`: city, WGS84 longitude/latitude, label, block_id;
- `metadata.json`: provenance, options, scenes, grid, statistics, hashes,
  sampling checks and explicit pending acceptance status;
- `observations.tif`: raw downloaded mask/permanent-water/support bands for SAR;
- `permanent_water.tif`, `observation_support.tif`: analysis-only diagnostics;
- `analysis_aoi.geojson`: actual analysis polygon.

Coverage denominators use the number of analysis cell centers, not the full
processing rectangle. Observation support is measured before permanent-water
exclusion. Unknown pixels are separately attributed to permanent water and to
unsupported/other non-permanent pixels. Area is pixel count times 900 m2 at 30 m.
This is raster cell area in UTM, not a hydrodynamic flooded-area estimate.

Sampling reuses the existing balanced randomized/sparse-first algorithm.
Separation applies across both classes at projected cell centers. CSV rounding
to eight decimals is checked against the same cells. Blocks are absolute UTM
1 km squares: `city_floor(easting/1000)_floor(northing/1000)`. No train/test split
or model fitting is performed by TG-20.

## Review assets

`pipeline.inventory_review.review(folder, old_sar_path, old_optical_path)` creates
new comparison assets and refuses an existing review output:

- `comparison.json`: nearest-neighbor alignment and common-valid-domain metrics;
- `training_points.geojson`, `spatial_blocks.geojson`;
- `pilot_review.qgs`: relative-path QGIS project with categorical mask styling;
- `preview.png`: three masks on the same analysis extent;
- `review_manifest.json`: hashes of review artifacts.

Load `pilot_review.qgs` in QGIS, inspect the AOI/river/floodplain context, points
and class boundaries, and overlay independent georeferenced event material.
QGIS is not installed in the execution environment; the project is structurally
tested, but visual acceptance in QGIS remains a human review step.
A matching SAR/optical result is method agreement, not independent validation.

## Tests and acceptance boundary

Run from the worktree root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

Tests cover the SAR threshold formula, legacy sampling, custom distance and
resolution, canonical aliases/AOIs, exact grid download/roundtrip, NoData,
point-to-mask labels, containment, reproducibility, absolute spatial blocks,
common-valid-domain IoU/Dice, QGIS asset structure, source immutability and
exclusive writes, including concurrent writers. Five pre-existing unrelated
`network` tests are excluded by the shared pipeline's default pytest policy;
the Atyrau EE execution is a separate real network integration exercise.

A successful run is a **real pilot, not final accepted flood inventory**.
Independent georeferenced validation, QGIS review and team methodology approval
remain necessary. See [the Atyrau pilot report](atyrau-pilot-2026-12-08.md).

## Team configuration confirmation (8 December 2026)

The final cities are Petropavl (priority MVP), Oral, Kulsary and Atyrau; Astana
is excluded. `config/cities.yaml` is the only bundled source of city/AOI/window
values. `src/pipeline/config.example.yaml` is now a deprecated forwarding pointer
without duplicate city coordinates. `download_dem.get_city_bbox` reads the
canonical schema and aliases; explicit custom historical bbox files remain
readable with a deprecation warning. No DEM processing was changed or executed.

Old SAR/optical CLI entrypoints delegate to the existing common-grid inventory
adapter and require a new run ID. Optical also requires an explicit method=s2
configuration and reference policy. Historical low-level detector defaults are
retained for explicit replay; operational windows come from Settings.

TG-16, TG-18 and TG-19 remain incomplete according to the team: approved weights
and real factor rasters are not available. This integration does not create
those outputs. GFM is being checked as the agreed reference / possible MVP
fallback, with no conversion of exclusions or missing data into negatives.

Further reports: [SAR/optical diagnosis](tg20-sar-optical-diagnostics.md) and
[GFM archive availability](tg20-gfm-availability.md).
