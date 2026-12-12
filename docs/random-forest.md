# Random Forest kernel — TG-22 / Task #80

`src/model/random_forest.py` trains a scikit-learn RandomForestClassifier from
TG-19 factor values at accepted TG-20 inventory points. This is a configurable
computational kernel. Real factors and scientifically accepted labels are still
required. Synthetic tests demonstrate software behavior only. Task #81 SHAP and
Task #82 maps/classes are implemented in companion modules; see
[the integrated workflow](tg22-integration.md). TG-23 evaluation remains separate.

## Base and dependency

This work depends on TG-21 PR #23, branch `TG-21-ahp-frequency-ratio`, head
`54325aa1ce437bb9dc1269440d85dddf3bdf3d06`. A future TG-22 PR should be stacked
on that branch until TG-21 is integrated, then rebased with approval. No open PR
was merged. The protected local TG-20 integration history was not imported.

The kernel reuses `read_raster`, `check_raster_grids`, `spatial_block_split`,
`validate_split`, `SpatialSplit` and `PointSamples` from TG-21 without editing them.

## Inputs and configuration

See `src/model/random_forest.example.yaml`. All numbers and factors in that file
are **synthetic examples**, not scientific choices or production defaults.
Paths are relative to the YAML file. Use Python 3.11 and `requirements.txt`.

- `features`: ordered list of unique `name`, `unit`, raster `path`; optional
  sorted numeric `categories` explicitly enables one-hot encoding. No final
  factor list is embedded. Units and feature semantics are caller declarations;
  numeric values cannot prove a unit is correct.
- Rasters: single band, same projected metric CRS, shape, resolution and affine
  transform. No implicit resampling or raster reprojection. This runner currently
  loads each factor into memory; large-window orchestration is future work.
- `inventory`: CSV with unique string sample IDs, numeric finite coordinates,
  declared point CRS and configured column names. Coordinates are transformed
  into the raster CRS. Labels must be literal `0` (validated non-flood) or `1`
  (flood). Only explicitly listed `excluded_labels` are excluded; other labels
  fail. Include the actual product's NoData/unknown tokens explicitly.
- `training`: required seed, CV fold count, missing policy, scoring and RF grid;
  optional target holdout fraction (default 0.3) and split state budget.
  `param_grid` keys are RF constructor names, without `rf__`. Seed and `n_jobs`
  cannot be overridden by HPO. `scoring` is one of `roc_auc`, `f1`, `accuracy`,
  `balanced_accuracy`. All search values must be declared before viewing holdout.
- Spatial groups: either `inventory.columns.group` references non-empty group
  IDs, or `blocks` specifies `block_size_m`, metric `origin` and `namespace`.
  Generated blocks use floor((coordinate-origin)/size). Do not namespace the
  same location differently across observations; supplied groups are trusted
  spatial assignments and must be scientifically justified by the caller.
- `experiment`: explicit `data_kind: synthetic_test|real` and `scope` records
  caller intent. It does not certify label quality. `scope` can describe a
  source city or pooled study; this implementation does not choose that policy.
  A run uses one common grid. Multiple city grids need explicit orchestration,
  CRS harmonization and a justified grouping protocol before pooling.
- `shared_split`: optional frozen CSV for subsequent runs; `output_directory`
  must be new. Existing outputs are never overwritten.
- Optional `context` declares `city_id`, `run_id`, `grid_id` from the shared pipeline.
  It records training territory separately from later inference territory. Jenks
  training-point fitting must retain that city/grid identity when supplied;
  transfer to a different territory uses frozen breaks.

## Cohort and missing data

Unknown/NoData labels, out-of-grid points and rows with all predictors NoData
are excluded with sample ID, original source row, group, label and reason retained.
Raster masks, NoData sentinels and nonfinite raster cells become missing predictors.
Malformed/non-numeric predictor arrays and undeclared categorical codes fail.
Duplicate IDs, conflicting labels in one raster cell, or one sampled cell assigned
to different groups fail. Repeated observations in one cell remain in one group.

`missing: error` rejects partial missing rows; `drop` excludes them;
`impute` retains partial rows and fits numeric medians / categorical modes in a
Pipeline. A training fold with an entirely missing feature fails rather than
inventing a value or silently dropping the column. Inference rejects wholly
missing rows and applies the saved policy and transformers to partial rows.
There is no inference-time refit. The caller must preserve eligible-cell masks
and call prediction on eligible batches only.

Cohort eligibility is determined before splitting without learned statistics.
The frozen split binds exact eligible IDs, labels, groups, positions and CRS; changing eligibility
causes an error on reuse. Do not recreate it to improve results. Exclusion records
support point/class/group coverage audits; excluded *area* needs a real raster
evaluation domain and is not inferred from point counts.

## Spatial protocol and leakage controls

1. Freeze one outer block split with both classes in train and test, using TG-21's
   seeded exact group subset optimizer. It approximates 70/30 by **point counts**
   subject to indivisible groups; actual fraction is recorded. The optimizer uses
   class presence only for feasibility, with no score-driven split selection.
   Exceeding its state budget fails explicitly.
2. Construct seeded StratifiedGroupKFold folds **inside outer train**. Each fitting
   and validation partition must contain both classes and disjoint spatial groups.
   Insufficient groups or an infeasible returned fold fails, with no random-CV
   fallback or seed search. Even when another assignment could be feasible, this
   kernel rejects an invalid splitter result and requires a reviewed protocol.
3. GridSearchCV clones a Pipeline per candidate/fold. Imputation is fitted only
   on that fold's fitting rows. Category vocabularies are externally declared.
   Select the best mean configured CV score; sklearn resolves exact ties by grid
   order. Refit only on outer train. Forest and splitter seed are fixed; search
   and forest use one worker. Exact reproducibility requires the same inputs,
   configuration, library versions and runtime environment.
4. Return immutable copies of the outer indices; retain all train/test IDs and
   CV memberships, candidate scores and fitted RF parameters. Training performs
   no holdout prediction, metric calculation, calibration or threshold selection.
   TG-23 can later use continuous class-1 scores for AUC and classes for F1,
   accuracy and Kappa on this unchanged holdout.

Distinct blocks do not enforce a distance buffer. Optional `min_separation_m`
checks nearest **sample** distance in projected metres for both outer split and
CV. Zero disables this additional check. A violation fails without changing the
holdout or silently removing rows. To use a buffered protocol, supply an approved
cohort/split with its spatial gap already present and set the required distance.
This point-distance check does not certify a full-area, one-block-width buffer;
that needs the approved areal masks. Block size/origin, spatial autocorrelation,
source support, separation buffers and contiguous folds require scientific
agreement. No block size in this change is an approved final choice.

Relevant methodology: `docs/methodology.md` in its current proposal at
`a0a1a289cfc3348ecf9ada72725aa5961c284516`, sections 2.3–2.5. It specifies nested
spatial validation, training-only fitting and a buffer where feasible. It describes
about 30% of blocks; TG-21's reusable optimizer instead approximates 30% of points.
These ratios can differ for unequal blocks; the shared split and scientific ratio
must be agreed for real runs. No methodology.md was available on main at the check.

## Shared split with AHP / FR

Python callers use the same prepared cohort and exact split object:

```python
from src.model.random_forest import freeze_split, save_split

split = freeze_split(data, rf_config)
save_split("approved-cohort-split.csv", data, split)
samples_for_baselines = data.baseline_samples()
# run_baselines(layers_for_baselines, samples_for_baselines, baseline_config, split=split)
```

`baseline_samples()` preserves prepared row order, labels, pixels and block IDs.
For file-based handoff, `cohort.csv` lists that order; `split.csv` includes sample
ID, original source row, block ID, label, partition, pixel, metric coordinates and CRS. `load_split` maps by ID,
so CSV row order is irrelevant, and validates group/class separation again.
TG-21's older CSV alone lacks sample IDs: use the Python SpatialSplit interface
on the identical prepared cohort or produce this shared manifest before fitting.
An imputed RF cohort may include pixels rejected by baseline factors; agree a
common valid cohort beforehand, normally with `drop`, and preserve those IDs.
No automatic model-specific holdout shrinking is allowed.

## Commands and artifacts

From the repository root:

```powershell
python -m pip install -r requirements.txt
python -m src.model.random_forest --config path/to/approved-rf.yaml
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python -m pip check
git diff --check
```

A successful CLI run writes `model.joblib`, `metadata.json`, `split.csv`, `cohort.csv`,
`manifest.json`, and finally `COMPLETE.json`. The serialized model declares
`artifact_kind: rf_training` before any exports are written. `load_model` rejects
an interrupted CLI bundle, missing exports/marker, checksum/file-set mismatch,
or split/cohort exports that disagree with the embedded records. The marker is
published without overwrite via a same-filesystem hard link. A failed run may
leave an incomplete directory; use a new destination for retries.

`save_model` on a model from the Python training API remains a standalone model
contract (payload + metadata), requiring no CSV exports. Unmarked older artifacts
are treated as legacy models, never certified as complete CLI runs. Use
`load_model(path, require_training_bundle=True)` wherever a complete training run
is required. Existing legacy artifacts are not rewritten or upgraded silently.
Metadata format v1 records the schema/units/order, transformed feature names,
configuration YAML, source checksums, cohort checksum, grouping/missing protocol,
exclusion records, sample and fold memberships, HPO results, actual holdout share,
RF parameters, library/Python versions and explicit score semantics.
The joblib file contains the fitted preprocessing and forest together. Its hash
is checked on loading; package versions must match. Joblib is an implementation
choice here, not a claimed Taiga-mandated format. Load only trusted artifacts.

```python
from src.model.random_forest import load_model

model = load_model("path/to/rf-output")
# batch is an ordered mapping: saved feature name -> numeric one-dimensional array.
classes = model.predict(batch)
rf_scores = model.score(batch)
transformed = model.transform_features(batch)
forest = model.estimator
names = model.transformed_feature_names
```

The last three objects form the handoff for Task #81: explain the fitted forest
on the identical transformed features and preserve the class-1 output meaning.
The SHAP module aggregates categorical one-hot contributions by signed sum.
The maps module provides windowed RF inference, exact Jenks and five-class COGs.

RF score is an uncalibrated class-1 score in the inventory sampling scheme.
It is not a calibrated probability of future real-world flooding. Real AUC/F1,
area capture, transfer quality and SHAP stability remain unmeasured; no target
metric is guaranteed. Accepted TG-19/TG-20 inputs, final schema/products/periods,
model scope, scientific block/buffer protocol and TG-23 evaluation domain remain
external dependencies.

References: [group CV](https://scikit-learn.org/1.7/modules/generated/sklearn.model_selection.StratifiedGroupKFold.html),
[training-only preprocessing](https://scikit-learn.org/1.7/common_pitfalls.html#data-leakage).
