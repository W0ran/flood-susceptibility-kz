# TreeSHAP for the fitted Random Forest — Task #81

`src/model/shap_explainability.py` explains a saved Task #80 model without fitting
the forest or preprocessing. It provides local points/cells, grouped global
importance, streaming per-cell GeoTIFFs and polygon summaries. It does not perform
Natural Breaks itself; the companion maps module implements Task #82. See
[the integrated workflow and TG-24 file handoff](tg22-integration.md).
Database/API/UI work and real flood experiments remain separate.

## Inputs and configuration

Install `requirements.txt` in the TG-22 environment. SHAP is pinned to 0.50.0;
Shapely 2.1.2 validates polygon topology. The previously checked RF, NumPy and
Rasterio versions do not need changes. Preserve the environment freeze alongside
experiments. The model loader requires its recorded package versions and verifies
its payload checksum. Load only trusted RF joblib files.

The YAML example contains **SYNTHETIC SOFTWARE TEST** settings and placeholder
paths. Copy it next to the inputs and edit its paths; paths resolve relative to
the YAML, not the shell's working directory. No numerical setting in the example
is an approved scientific decision.

Required `shap` settings:

| Key | Contract |
| --- | --- |
| feature_perturbation | Explicit `interventional` or `tree_path_dependent`; no automatic mode |
| model_output | `raw` or `probability`; path-dependent supports `raw` only |
| background_selection | `seeded_train_sample` for interventional; `none` for path-dependent |
| background_size | Positive train sample count for interventional; 0 for path-dependent |
| seed | Fixed integer for sampling without replacement |
| batch_size | Maximum rows per TreeExplainer call |
| atol, rtol | Per-row check: error <= atol + rtol * abs(class-1 RF score) |
| export_atol | Separate absolute tolerance after dtype conversion and rereading |

`spatial` requires a positive `window_size`, `dtype: float32|float64` and finite
`nodata`. A sentinel that collides with a valid cast output fails. An unrealistically
tight export tolerance fails; it never triggers an automatic tolerance increase.

`rasters` and optional `background_rasters` are mappings in the exact saved factor
order. Names, numeric schema, categorical codes and transformed dimensions are
checked against the fitted pipeline. Rasters must be single-band with identical
CRS, transform, resolution and dimensions. Metric projected grids are required
for coverage areas. Grid checks reuse TG-21 functions with zero-stride metadata
views; these checks do not allocate whole-city rasters. No implicit resampling,
unit conversion or reprojection occurs.

Spatial exports record `city_id`, `run_id` (default `shap-export`), `grid_id`
and `grid_sha256`. Supply the pipeline grid ID for integrated runs; if omitted,
`grid_id` is `grid-sha256:<geometry digest>`. The digest binds CRS, six affine
coefficients and shape regardless of a human-readable alias. Task #82 requires
the same city/grid ID and verifies actual geometry, model/split/schema/output
space and experiment. A derivative may have a new run ID. Old spatial exports
without grid/run identity remain readable by `validate_spatial`, but must be
regenerated with explicit identity before new map ingestion; no implicit relabelling.

## Background and output semantics

For interventional SHAP, `background_rasters` must match the checksums and grid
of the RF training factors recorded by Task #80. The kernel reads values only
at IDs/pixels marked **train** in the saved model's split. It orders IDs, samples
without replacement with the configured seed, applies fitted preprocessing and
records selected IDs plus a transformed background hash. A requested size larger
than the train cohort fails. An explicit Independent masker preserves the full
configured size instead of silently subsampling it to 100 rows. A subsequent
equality check rejects an unexpected SHAP background change. Source checksum
verification reads file bytes for integrity, never holdout statistics for selection.
Models saved through the bare Python training API without factor-source checksums
cannot use this verified-raster background route; provide a provenance-complete
Task #80 artifact. No unverified background injection is accepted.

Path-dependent mode receives no external background. It uses training sample
path counts already stored in fitted trees. This is a different dependence
assumption, not an interchangeable scientific default. No preprocessing is refitted.

For this supported sklearn RandomForestClassifier, `raw` tree output is class
score space, as is `probability`. Neither means a calibrated probability of a
future real-world flood. Log-loss/log-odds and other model types are rejected.
Every calculated row is checked against `model.score` in the same space. Class 1
is located in `estimator.classes_`; it is never assumed to occupy a fixed column.
SHAP 0.50.0 returns RF arrays shaped `(samples, transformed_features, classes)`
and one expected value per class. The adapter verifies dimensions and also accepts
the explicit legacy list-of-class-matrices layout; ambiguous layouts fail.

## Signed grouping and importance

The fitted ColumnTransformer's `output_indices_` and actual column selectors
map transformed columns back to original factors. Widths are checked against
the saved categorical vocabulary. Grouped phi is the **signed sum** of category
contributions, preserving original factor order and additivity. Global/zone
importance is `mean(abs(grouped_phi))`, calculated after grouping. It is not the
sum of mean absolute one-hot contributions. This is a sum of transformed-feature
attributions; it is not a separate grouped-coalition Shapley calculation.
Interventional explanations of encoded inputs carry that method's feature
dependence assumptions, requiring scientific review for correlated categories.

Local importance is `abs(grouped_phi)`; signed contributions remain separate.
Percentages normalize grouped absolute values locally or mean absolute values
for summaries. All-zero contributions yield 0% for every factor. Ranking is
descending importance with ties resolved by saved schema order (ordinal ranks).
Percentages are presentation fields and never enter the additive identity:

`base_value + sum(signed grouped_phi) = class-1 RF score`.

Both transformed and grouped sums are checked for every explained row. Raw signed
values, base and score are retained. SHAP explains this model, not physical causes.

## Local points and selected cells

```python
from src.model.shap_explainability import (
    RFExplainer,
    SHAPConfig,
    explain_cells,
    local_records,
    save_local,
    load_local,
)

engine = RFExplainer(model_directory, SHAPConfig(**settings), background_rasters)
result = engine.explain(ordered_numeric_columns)
records = local_records(engine, result, sample_ids, city_id, zone_id)
save_local(
    engine,
    ordered_numeric_columns,
    sample_ids,
    output_directory,
    city_id=city_id,
    zone_id=zone_id,
)
metadata, arrays = load_local(output_directory)
cells = explain_cells(engine, raster_paths, eligible_mask_path, integer_row_col_pairs)
```

Local input is an ordered mapping from original factor name to numeric 1-D
arrays. Missing/category handling reuses `model.transform_features`. Fully missing
rows fail. Partial rows are imputed only for the saved `impute` policy; otherwise
the caller must supply eligible complete rows. `explain_cells` verifies the grid,
bounds and explicit eligibility before extracting values. Excluded cells fail
instead of receiving zero SHAP. Sample/city/zone IDs must be non-empty strings.

Local bundles contain `explanations.npz` (original values, transformed and grouped
phi, base, score, IDs), `local-records.json`, `global-summary.json`, metadata and
integrity markers. NPZ loading uses `allow_pickle=False`, validates shapes,
signed grouping and both additive identities. Local selected batches are kept
in memory; use raster streaming for full-city coverage.

## Spatial processing and safe publication

```powershell
python -m src.model.shap_explainability --config path/to/shap.yaml
```

The explicit `eligible_mask` shares the factor grid: 1 permits consideration;
0 or masked NoData excludes a cell. Other valid codes fail. This mask must encode
the approved unknown/water/cloud/analysis policy; the software does not infer it
from unapproved flood candidates. All predictors missing excludes the cell.
For partial missing rows, `impute` retains them, `drop` excludes them and `error`
fails. Masked/sentinel/nonfinite raster predictors become missing. Undeclared
categorical codes in retained cells fail. Excluded cells receive NoData, never 0
contribution. Genuine zero SHAP remains a valid value.

Each window loads factor values, builds eligibility and runs SHAP in configured
batches. At most one window's SHAP arrays are retained, plus the fixed background
and summary accumulators. No city-wide SHAP matrix is built. Separate original
factor files `shap_000.tif`, etc., plus `base.tif`, `rf_score.tif` and `valid.tif`
share the input grid/extent. Index-to-feature mapping is stored in metadata.
SHAP/base/score units are dimensionless `class_1_rf_score`, recorded as TIFF tags;
original factor units are preserved in the schema. `valid.tif` has 1 for produced
cells and 0 for excluded cells. It is an eligibility output, not a SHAP contribution.

Every valid cell is checked before writing. Dtype conversion records maximum
per-value rounding and additive error versus the original RF score. All finished
rasters are then reread window by window; common masks/grids, dtype/NoData/units,
cell count and stored base + sum(phi) versus stored score are checked separately
with arithmetic promoted to float64. `validate_spatial` repeats these checks.

Writes go into a private same-filesystem temporary directory. After all writers
close and checks pass, a new destination directory is reserved without overwrite.
Each complete file is published by no-clobber hard link, manifest next, and
`COMPLETE.json` **last**. Each visible raster is already fully written; consumers
must require the bundle completion marker before treating the whole set as ready.
The marker hashes the manifest; the manifest hashes every payload/metadata file.
`verify_bundle`, `load_local`, `validate_spatial` and `aggregate_zones` reject
missing/corrupt markers, files or checksums. An interrupted publication may leave
an explicitly incomplete directory; it is not silently overwritten on retry.
Filesystems without hard links fail closed. Source/previous output files are
never overwritten or deleted. This is a GeoTIFF bundle, not a claim of COG output.

## Cities, districts and arbitrary polygon zones

Pass GeoJSON Polygon/MultiPolygon dictionaries with explicit `zone_id`, `city_id`
and `kind: city|district|polygon`, plus `zones_crs`. The declared CRS must exactly
match the raster CRS. Shapely rejects invalid topology/nonfinite coordinates;
empty polygons are permitted and produce empty summaries. No administrative
boundaries are downloaded or invented. An analysis AOI is not an administrative
district. The complete raster domain also gets a `city_domain` summary, labelled
as that computational domain rather than an approved municipal boundary.

Selection uses GDAL polygon rasterization with `all_touched=False`: pixel-centre
inclusion and GDAL boundary tie behavior. Zones are clipped to the raster footprint;
overlapping zones are counted independently. Domain count and NoData fraction
refer to selected pixels **inside that footprint**, not the whole polygon outside
data coverage. Valid area is count times the affine determinant in square metres.

`zone-summaries.json` records domain/valid cells, valid area, coverage/NoData share,
mean signed phi, mean absolute grouped phi, importance/ranking/percentages and mean
base/score. Numeric feature values have a mean over observed original values;
categorical codes are not averaged. Missing raw values remain unavailable even
when preprocessing imputed the prediction. Empty zones have count/area 0,
means/ranks/percentages null; NoData fraction is null for a zero-pixel domain,
and 1 for an in-grid zone with no eligible cells.

Export-time summaries use the original float64 explanations. Reaggregation from
a float32 bundle uses saved raster precision; small rounding differences between
these routes are expected and bounded by the recorded export checks.

`aggregate_zones(bundle, zones, zones_crs, city_id=...)` streams a verified saved
bundle for new zones without recalculating SHAP. Raw feature values are unavailable
in this route and explicitly null; original factors remain identified by source
path/hash in metadata. This interface does not create a DB, endpoint or UI.
The requested city ID must match the saved bundle. Reaggregated records retain
the source experiment/data kind, synthetic notice, context and manifest hash.
Individual local JSON records also retain experiment/data kind, synthetic notice
and split identity, so extracting a record does not discard that marking.

## Output contract and limitations

The JSON records expose city/zone/model/feature IDs, feature value when available,
signed contribution, separately named importance, base/RF score (or their named
means for aggregate records), aggregation method, valid coverage and provenance.
This is a versioned file handoff for future TG-24/TG-25/TG-30, not a final DB schema.
Metadata includes the model hash, training-cohort identity, schema/mapping, observed
SHAP format/class order, background IDs/hash/semantics, configuration, versions,
sources/mask hashes, zones/rasterization rule, grids, coverage and error maxima.

Real accepted factors, eligibility masks, model scope, background assumptions,
sample size, output choice, tolerances and approved city/district boundaries still
need scientific agreement. No real city findings, calibration claim, SHAP stability
experiment or acceptance metric follows from the synthetic tests. Synthetic
artifacts carry an explicit `SYNTHETIC SOFTWARE TEST` notice.

Validation: `python -m pytest -q`, `python -m ruff check .`, format-check only
changed/new Python files, `python -m pip check`, `git diff --check`.
The four inherited formatting issues remain untouched.

Reference: [TreeExplainer output/background contract](https://shap.readthedocs.io/en/latest/generated/shap.TreeExplainer.html).
