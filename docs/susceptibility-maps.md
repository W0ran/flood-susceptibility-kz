# Five-class RF susceptibility maps — Task #82

`src/model/susceptibility_maps.py` converts verified continuous RF scores into
five Fisher/Jenks Natural Breaks classes. It saves continuous/classified COGs,
eligibility, exact class boundaries, legend/statistics, provenance and optional
diagnostic PNG. It reuses Task #80 fitted RF and Task #81 bundles. No real-city
results, database/API/tiles implementation or final TG-22 acceptance is claimed.

Class terminology follows `docs/baselines.md`: **1 Very low, 2 Low, 3 Moderate,
4 High, 5 Very high**. No quantile or equal-interval fallback is used.

## Exact Fisher/Jenks algorithm

`fit_jenks(values, max_unique=...)` minimizes the sum of within-class squared
deviations over five contiguous nonempty groups of sorted scores. Identical
scores are represented once with their exact frequency. This is an exact
frequency representation, not a histogram approximation or sampling.

The dynamic program considers every eligible previous class boundary. Segment
variance uses weighted incremental Welford updates, avoiding subtraction of large
nearly equal squared sums. Scores are translated/scaled during the objective
calculation; this preserves the optimum, and group summaries/SSE are saved in
original score units. Ties choose the earliest preceding boundary in sorted
order. Arithmetic is float64; “exact” means exhaustive DP optimization of the
supplied floating-point data, not symbolic arithmetic.

For `u` unique values, time is O(5*u²), state memory O(5*u), plus input records.
An explicit `max_unique` resource budget is checked before DP allocation. Excess
work fails clearly; there is no hidden sampling, histogram, jitter or approximate
result. Large-area map application and RF inference stream windows. Fitting
uses eligible occupied training cells rather than every pixel in the city.

Fewer than five unique eligible fitting scores fails. Repeated/equal values
are never separated. NaN/Inf, masked NoData and explicit exclusions are omitted;
other finite eligible values outside [0,1] fail. An empty valid domain fails.
No extra boundaries are invented to obtain five occupied classes.

## Boundaries and reapplication

The mathematical optimum identifies gaps between groups, not a unique number
inside an unoccupied gap. The saved convention takes the midpoint of each
optimal inter-class gap. It also saves each fitted group's observed min/max,
count, mean and SSE. This convention preserves the exact optimal partition;
it does not create an additional fitted class. Global endpoints 0 and 1 are
the RF score support, so scores beyond the fitting min/max remain classifiable.

Six boundaries strictly increase from 0 to 1. Intervals are:
`[0,b1], (b1,b2], (b2,b3], (b3,b4], (b4,1]`.
An internal boundary belongs to the lower class. The implementation uses
`searchsorted(..., side='left')`. Exact duplicates receive the same class.
If floating-point resolution cannot represent the required strictly increasing
boundaries, fitting fails instead of adding jitter.

`save_breaks` publishes an immutable standalone JSON with a checksum identity;
`load_breaks` validates it. Map bundles include the same `breaks.json`. Fixed
application calls no fitting. All five class definitions/statistic rows remain,
even if a different application domain occupies only one or two classes.
It never adjusts approved boundaries merely to fill empty application classes.

## Fitting domain and leakage controls

`MapConfig.fitting_domain` is required:

- `training_eligible_points`: take saved **train** IDs/pixels from the fitted RF's
  frozen outer split, intersect with the score eligibility and deduplicate repeated
  occupied cells. Each retained cell has weight 1. Repeated IDs at the same cell
  do not multiply its weight. Both the split's group separation and absence of
  train/test pixel overlap are validated. The score grid must match the original
  training grid. Missing/ineligible train IDs are recorded. No holdout values are
  passed into Jenks. This is an explicit supported protocol, not an assertion that
  inventory-point fitting is the team's final scientific choice.
- `fixed_breaks`: read a previously saved/reviewed rule unchanged. By default it
  must belong to the same RF model. Cross-model reuse requires explicit
  `allow_cross_model_fixed: true` and a nonempty `approval_reference`; that field
  records a caller declaration and does not itself certify scientific approval.

There is no automatic whole-city fitting mode. Whole-domain descriptive mapping
would need an independently labelled scientific protocol before implementation.
No AUC/F1/capture target is computed or used for fitting. Full-raster hashes and
coverage are retained for integrity/descriptive statistics, not model selection.
Changing holdout values changes source provenance but leaves fitted boundaries
and the hash of actual fitting scores unchanged. Classification identity includes
full fitting provenance, so that identity can change with a source-file hash.

Boundaries are fitted/applied on the configured persisted score precision. A
float32 conversion, if requested, happens before fitting and is recorded with
maximum cast error. The categorical map is always derived from the exact encoded
continuous values later persisted. This avoids disagreement near boundaries.
No RF/preprocessor refit is performed.

## Verified inputs and direct RF inference

The main route accepts the completed Task #81 spatial bundle. Its manifest,
COMPLETE marker, every payload hash and raster/additivity contract are checked
before score data are used. It reads `rf_score.tif` and `valid.tif` and confirms
the bundle's model ID against the loaded RF payload. SHAP is not recalculated.

An alternative `infer_rf_scores(model_directory, factor_paths, eligible_mask,
output_directory, config, context, expected_grid=...)` produces a completed
`rf_score` bundle directly from saved RF inference. It reuses fitted preprocessing,
exact factor order, grid checks and Task #81 reading/window helpers, and calls
only `model.score`. It never creates TreeExplainer. The resulting bundle can be
passed to `build_maps`. Existing model/background/SHAP artifacts are not altered.

The explicit eligibility mask uses 1 for candidates, 0 or masked NoData for
exclusions. Under saved RF `impute`, partial predictor rows are imputed; under
`drop` they are excluded; under `error` they fail. Fully missing cells are excluded.
Undeclared categorical codes fail. For score inputs, nonfinite cells are excluded,
and finite eligible out-of-range scores fail. Excluded cells become class NoData 0,
never Very low. True class 1 remains a separate valid value.

## Configuration and city/grid integration

See `src/model/susceptibility_maps.example.yaml`. Copy the example next to inputs;
paths resolve relative to that YAML. Values/palette there are marked **SYNTHETIC
SOFTWARE TEST** and provisional. The mathematical kernel has no city bbox, dates,
legacy ID aliases or competing city registry. `MapContext(city_id, run_id, grid_id)`
accepts the canonical identifier and grid identity from the shared pipeline;
optional `expected_grid` supplies `crs`, six affine coefficients and `shape` for
an additional exact check. Source grid geometry is always retained in metadata.
The source city/grid identity must equal `MapContext`; it cannot be replaced
while deriving a map. A new derivative `run_id` is valid and the source run is
recorded separately. Source grid metadata/digest must match actual raster geometry
even in fixed-breaks mode. Model ID, split ID, ordered feature schema, class-1
output space, experiment/data kind and synthetic notice must also agree.
Legacy score exports without this context must be regenerated explicitly.

Current project scope is Petropavl (`petropavl`), Oral (`oral`), Kulsary (`kulsary`),
Atyrau (`atyrau`); Astana is explicitly rejected. The caller obtains identifiers
and grids from the shared pipeline's `config/cities.yaml` when available. No
unfinished PR #15–18 stack is imported. Feeding that registry through a future
adapter does not change Jenks mathematics or map generation. Synthetic runs use
synthetic city/grid IDs and never pretend to be real municipal products.

```powershell
python -m src.model.susceptibility_maps --config path/to/maps.yaml
```

```python
from src.model.susceptibility_maps import build_maps, infer_rf_scores, verify_maps

# config/context are explicit MapConfig/MapContext instances.
infer_rf_scores(model_directory, ordered_factor_paths, eligible_mask,
                new_score_directory, config, context)
build_maps(model_directory, new_score_directory, new_map_directory, config, context)
checked = verify_maps(new_map_directory)
```

## COGs, publication and validation

Outputs: `rf_score.tif` (configured float32/64, NoData -9999), `classes.tif`
(uint8, IDs 1–5, NoData 0) and `valid.tif` (uint8 0/1, NoData 255). The score
is an uncalibrated class-1 sampling score. It is not a future flood probability.
Grid/CRS/extent/shape/resolution are shared exactly; metric projected CRS is
required. Areas use the affine determinant in projected square metres.

TG-21 `export_cog` accepts in-memory RasterLayer/MemoryFile and would require
whole-raster allocation here. The streaming adapter instead reuses its COGConfig,
lossless options and the same Rasterio/GDAL COG CreateCopy primitive on closed
window-written files. TG-21 source modules are not edited.

COGs use internal square tiles, configured DEFLATE/LZW/ZSTD and BigTIFF IF_SAFER.
Score overviews use AVERAGE; categorical/valid overviews use NEAREST. COG driver
layout tags, tiling/block shape, compression, overview presence when size exceeds
the block and actual overview pixels are checked. Verification regenerates a
temporary reference from full-resolution pixels with `OVERVIEWS=IGNORE_EXISTING`,
then compares every stored overview in bounded tile windows for the required
NEAREST/AVERAGE behavior. A correct user tag cannot certify wrong pixels.
GDAL cache is limited to 64 MiB during validation; Python reads are at most one
configured tile, and the reference requires O(raster size) temporary disk/I/O.
Base-resolution
continuous values must roundtrip exactly. All final classes are reread and compared
to applying the saved rule to the saved score; common masks, units, colour table,
grid/area and per-class statistics are checked. This is a concrete GDAL-produced
and technically checked COG, not a relabelled ordinary GeoTIFF. The checks are
recorded; no claim of a separate external full TIFF-offset conformance audit is made.

Private same-filesystem temporary files are fully closed/checked before publication.
The shared Task #81 publisher reserves a new directory, hard-links complete
files without overwrite, publishes hashes/manifest, and COMPLETE last. The Task #82
validator recognizes its distinct `susceptibility_maps`/`rf_score` kinds without
changing Task #81's narrower SHAP validator. Partial/corrupt bundles fail closed.
Existing outputs are never overwritten; retries use new directories. Hard-link
support and adequate scratch disk space are required. Temporary source + COG
copies consume disk, while computation remains windowed.

## Legend, statistics and future handoff

`legend.json` and `class-statistics.csv` include ID/name, exact lower/upper bounds,
inclusion rules, pixel count, area, share of valid area and configurable colour
for all five classes. Palette status is explicitly provisional. PNG is a pixel-grid
diagnostic with a legend, not a real-city basemap; Pillow 12.0.0 is the sole new
dependency for this optional rendering. No existing dependency needs an update.

Metadata v1 records city/model/run/grid/split/classification IDs, source hashes,
fitting provenance/seed/method, coverage/domain/valid/NoData areas, class counts,
palette, units, cast error, COG checks and versions. `breaks.json` has a checksum
classification ID and version. Continuous/classified/mask filenames and units form
the file contract for later PostGIS, REST, tiles/export and city/layer comparison.
No DB schema, endpoint, tile server or UI is implemented here.

The area share of classes 4/5 is not observed flood-area capture. TG-23 still needs
accepted flood reference data, the common independent spatial evaluation domain
and frozen class rule. Per-city refitted legends are not automatically comparable
absolute susceptibility levels; common versus city-specific boundaries remains
a scientific decision. Real factors, accepted labels/masks, class-fitting domain,
palette, calibration/transfer and approved city coverage remain external decisions.

Run full pytest, Ruff check, format-check changed/new Python files, pip check and
git diff --check. The four known inherited formatting issues stay unchanged.

References: [weighted Fisher/Jenks objective and complexity](https://www.geodms.nl/docs/fisher%27s-natural-breaks-classification-complexity-proof.html),
[GDAL COG driver](https://gdal.org/en/stable/drivers/raster/cog.html).
