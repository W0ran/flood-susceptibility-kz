# Atyrau Sentinel-1 real pilot: 8 December 2026

Status: real pilot, not final accepted TG-20 inventory. No push, commit, merge,
Taiga change or existing-PR modification was performed.

## Provenance and files

Integration worktree: `codex/TG-20-pipeline-integration`, based on TG-20
`24c37ee1d802cd5c2599f336d4d1faa82e1caf56`; shared stack
`6b41bece5b47f07dcece997d53dfd062a0eee406` (PR #15-18).

Result directory relative to this worktree:
`data/processed/atyrau/inventory/atyrau-s1-20261207-pilot02/`.
The run ID retains the date on which execution started; metadata UTC is
2026-12-07T19:01:35, which is 8 December in Asia/Qyzylorda.

Required artifacts are `flood_mask.tif`, `training_points.csv`, `metadata.json`.
Review artifacts are `comparison.json`, `preview.png`, `pilot_review.qgs`,
`training_points.geojson`, `spatial_blocks.geojson`, `review_manifest.json`.
Additional `verification.json` records the independently recomputed checks,
original-data hashes, source hashes, environment and Git state.
`integration_manifest.json` distinguishes content changes from normal Windows
CRLF/LF checkout differences against the shared-stack commit.
Diagnostics are `observations.tif`, `permanent_water.tif`,
`observation_support.tif`, `analysis_aoi.geojson`.

The first run, `atyrau-s1-20261207-pilot01`, is retained unchanged. It had 23
additional boundary NoData pixels caused by EE/local polygon rasterization
and must not be preferred over pilot02. No thresholds changed between runs.

Original results remain in the original checkout under
`data/processed/flood_inventory/atyrau/` and
`data/processed/flood_inventory_optical/atyrau/`.
Their full paths and mask SHA256 values are recorded in `comparison.json`.

## Actual configuration and observations

Reference `[2023-08-01, 2023-10-15)`, event `[2024-04-10, 2024-05-20)`.
Cloud project: `extended-inn-423320-f9`, existing EE authorization.
AOI and grid come directly from the shared Settings/AOI/Grid implementation,
not the old urban rectangle. Analysis buffer 5 km; processing buffer 20 km.
EPSG:32639, 30 m, width 2348, height 2176,
transform `[30, 0, 532860, 0, -30, 5251620]`.
Class values 0/1, uint8 NoData 255; no bilinear interpolation.

| Track | Reference images | Event images | Event dates |
|---|---:|---:|---|
| Ascending 57 | 6 | 3 | Apr 19, May 1, May 13 |
| Ascending 130 | 6 | 4 | Apr 12, Apr 24, May 6, May 18 |
| Descending 108 | 6 | 4 | Apr 11, Apr 23, May 5, May 17 |

18 reference and 11 event scenes are selected over the analysis polygon.
Acquisition IDs and timestamps are in metadata. Track A130 covers only part of
the AOI; combined pixel-level support is 100%. At least two valid reference
observations and one valid event observation from a matching track are required.

## Actual raster and sample statistics

| Quantity | Result |
|---|---:|
| Analysis pixels | 1,490,820 |
| Rasterized analysis area | 1,341.7380 km2 |
| Processing-grid pixels outside analysis (NoData) | 3,618,428 |
| Valid classified pixels | 1,479,799 (99.2607% of analysis) |
| SAR flood candidates | 770,689 = 693.6201 km2 |
| Classified non-flood | 709,110 = 638.1990 km2 |
| Unknown within analysis | 11,021 (0.7393%) |
| JRC permanent water, excluded from both classes | 11,021 = 9.9189 km2 |
| Unknown non-permanent pixels | 0 |
| Observation-supported analysis pixels | 1,490,820 (100%) |
| Flood / non-flood sample points | 200 / 200 |
| Occupied 1 km spatial blocks | 347 |
| Minimum pair distance at projected cell centers | 127.2792206 m |
| Sampling seed | 42 |

Every point is inside analysis AOI, matches its raster label and computed
block_id, and is reproduced by a second sampling pass with the same seed.
The requested 120 m minimum is satisfied. Coverage says observations exist;
it does not establish correctness of the classification.

## Comparison with previous results

Old SAR: 195.4782 km2; old optical: 2.0583 km2, both within the old urban extent
and March reference / April event windows. Whole-map areas are not comparable
to the new 5 km buffered analysis extent. The table uses common valid pixels
only, on one exact 30 m grid with nearest-neighbor categorical resampling.

| Pair | Common valid area km2 | First flood pixels | Second flood pixels | Both flood pixels | IoU | Dice |
|---|---:|---:|---:|---:|---:|---:|
| New SAR / old SAR | 718.5780 | 364,960 | 217,198 | 147,984 | 0.3408403 | 0.5083981 |
| New SAR / old optical | 642.8115 | 310,233 | 2,287 | 1,931 | 0.0062172 | 0.0123576 |
| Old SAR / old optical | 642.8115 | 183,520 | 2,287 | 1,773 | 0.0096341 | 0.0190843 |

These are method-agreement metrics, not independently measured accuracy.
The old SAR flood total (217,198 pixels) decomposes into:

- 1,773 also optical flood;
- 181,747 optical non-flood;
- 33,678 optical NoData.

Therefore cloud/reference exclusions alone do not explain the roughly 95-fold
old area difference: most old SAR candidates are optical non-flood even on
jointly observed pixels. Neither source is verified ground truth.

## Controlled temporal sensitivity

Additional diagnostic only:
`data/processed/atyrau/inventory/atyrau-window-diagnostics-20261208/`:
`window_sensitivity.tif`, `provenance.json`, `results.json`.
Three combinations were computed with the original detector, unchanged
thresholds and tracks; the fourth comes from pilot02. Each row below uses the
same 798,420 old-SAR-valid pixels (718.578 km2), so AOI changes cannot explain
these differences.

| Reference | Event | Candidate area km2 |
|---|---|---:|
| March 1-25, 2024 | Apr 1-May 1, 2024 | 195.4782 |
| Aug 1-Oct 15, 2023 | Apr 1-May 1, 2024 | 256.8357 |
| March 1-25, 2024 | Apr 10-May 20, 2024 | 276.0363 |
| Aug 1-Oct 15, 2023 | Apr 10-May 20, 2024 | 328.4640 |

All interval ends are exclusive. Replaying the original windows gives exact
pixel-for-pixel agreement with the saved old SAR mask on its valid domain
(IoU, Dice and label agreement all 1.0). This is direct evidence that the
integration preserves the original detector's classification on comparable data.

Changing only the reference adds 61.3575 km2; changing only the event window
adds 80.5581 km2. Changing both adds 132.9858 km2. Effects interact and are not
additive. The rest of the new total, 365.1561 km2, lies outside the old-SAR-valid
domain; this is a support/extent difference, not evidence of increased flood area.

SAR takes a union over dates/tracks, whereas the optical classifier requires
repeat water observations, strict dry reference, connected components and a
stronger permanent-water exclusion. More event observations can change a union
without corresponding persistent inundation. Seasonal surface changes, dry
smooth surfaces, wet soil, vegetation and residual speckle are plausible sources
of SAR/optical disagreement; their contribution has not been independently
quantified. Do not equate every dark or changing SAR pixel with river flooding.

## Independent material and scientific limits

The official Atyrau emergency department reported 428 cm on April 26 versus a
550 cm danger level, with 239.7 km of protective dams:
[official April 26 report](https://www.gov.kz/org/emer-atyrau/press/news/details/760113?lang=ru).
On May 17 it reported 560 cm versus 550 cm, together with riverbank protection:
[official May 17 report](https://www.gov.kz/org/emer-atyrau/press/news/details/772756?lang=ru).
These independent records support including May observations and establish
high-water timing; they provide neither a georeferenced flooded-area polygon
nor evidence that 693.6201 km2 inside this AOI flooded. Exceeding a river-gauge
threshold does not imply failure of protective dams or inundation of the city.

The existing repository validation document already warns about substantial
SAR spatial noise and unverified April candidate extent. That warning remains
applicable. The pilot image likewise shows very extensive, speckled candidates.
Its size and very low agreement with old optical results are reasons to retain
pilot status and review it critically, not to adjust thresholds to hit sample
counts. Optical and SAR windows also differ, so disagreement cannot itself
establish which observations are wrong.

No suitable independent georeferenced Atyrau reference layer was available in
this execution. No independent pixel accuracy, recall, precision or acceptance
claim is made. No QGIS executable was available; the QGIS project and raster
georeferencing are structurally checked, with manual inspection still pending.

## Remaining work

1. Review pilot02 in QGIS against river/floodplain context, dated reference
   imagery and available official/independent georeferenced material.
2. Obtain an independent Atyrau flooded-area reference with dates, spatial
   coverage and provenance; define an evaluation domain and count coverage as
   well as agreement. Do not treat agreement between two derived satellite
   methods as independent validation.
3. Agree the inventory methodology and whether any change to temporal
   aggregation, masking or reference policy is justified by validation. Keep
   present thresholds and results as an auditable baseline.
4. Confirm other-city AOIs and optical reference policy before their runs.
   No production masks for Kulsary, Petropavl or Oral were produced here.
5. Complete TG-20 scientific acceptance and team review before treating the
   sampled pilot labels as accepted training/validation inventory for TG-21/22.
