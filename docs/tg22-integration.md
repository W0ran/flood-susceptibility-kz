# TG-22 integrated file workflow

Tasks #80–82 implement RF training, TreeSHAP and five-class Fisher/Jenks COGs.
They reuse TG-21 spatial contracts without changing that code. Synthetic tests
establish software behavior; accepted real factors/inventory, scientific settings,
real-city outputs and TG-23 evaluation remain required for scientific acceptance.

## Ordered execution

Use Python 3.11, install `requirements.txt`, and run from the repository root.
Copy the three `src/model/*.example.yaml` files next to your inputs and edit their
paths/settings. The examples describe synthetic software fixtures only. Paths
resolve relative to each YAML; every output directory must be new.

1. Supply ordered factor rasters, units/categories, inventory columns/CRS,
   spatial groups or block protocol, explicit experiment kind/scope and training
   context. Freeze the shared outer split before HPO. Optional `shared_split`
   reuses the common cohort with TG-21; no test-driven cohort changes.
2. Train and persist the fitted preprocessing + RF, split/cohort and completion
   manifest. All learned preprocessing and spatial HPO use train only.
3. Explain that saved model on the target factors/mask, with explicit TreeSHAP
   assumptions and the same target city/grid identity as later maps. Supply
   approved polygon zones in the raster CRS if zone summaries are needed.
4. Build maps from the completed SHAP bundle. Choose training-only Jenks on the
   original training grid/territory, or apply previously frozen `breaks.json`.
   A derivative gets its own run ID; source city/grid identity is retained.

```powershell
python -m src.model.random_forest --config runs/rf.yaml
python -m src.model.shap_explainability --config runs/shap.yaml
python -m src.model.susceptibility_maps --config runs/maps.yaml
```

For an alternative route without TreeSHAP, call the Python API after loading a
completed model. Construct `MapConfig` and `MapContext` from the reviewed settings
and shared city/grid registry; keep ordered factor paths identical to the schema:

```python
from src.model.susceptibility_maps import infer_rf_scores, build_maps, verify_maps

infer_rf_scores(
    model_dir,
    ordered_factor_paths,
    eligible_mask,
    new_score_dir,
    config,
    score_context,
    expected_grid=target_grid,
)
build_maps(model_dir, new_score_dir, new_maps_dir, config, map_context, expected_grid=target_grid)
checked = verify_maps(new_maps_dir)
# fixed_breaks=reviewed_breaks_path is required when config uses fixed_breaks.
```

Inference and SHAP use fitted preprocessing without refitting. Full-missing cells
are excluded; partial missing values follow the saved error/drop/impute policy.
Score is the uncalibrated class-1 RF sampling score. SHAP phi/base and that score
share output space. Float export errors are recorded and additivity is checked
after rereading. Jenks is fitted/applied to the encoded continuous values; classes
1–5 and their continuous source always agree at base resolution.

## Identity and completion

- `model_id`: SHA-256 of the saved `model.joblib`; no derivative changes it.
- `split_id`: SHA-256 of canonical sorted-key compact JSON of frozen split records.
  Training metadata includes `cohort_sha256` binding values and split records.
- `city_id` and `grid_id`: shared-pipeline declarations retained from the score
  source. `grid_sha256` additionally binds actual CRS, affine transform and shape.
  Geometry checks cannot independently prove a city name is correct. Supply
  `expected_grid` from the approved registry for an independent target check.
- `run_id`: identity of this artifact; `source_context` preserves the upstream run.
  Optional RF `training_context` identifies the training territory separately.
- `classification_id`: canonical content hash of the saved versioned Jenks rule,
  including fitting model/split/source provenance. Fixed application preserves it.
- `experiment.data_kind` (`synthetic_test` or `real`), scope and `artifact_notice`
  follow the saved model and must agree in source bundles. Reaggregated SHAP
  summaries retain this marking. `real` records a caller declaration; it is not
  automatic scientific validation of inputs.

RF CLI bundles explicitly declare `artifact_kind: rf_training`. Their four payloads,
manifest and final COMPLETE marker are all required, including agreement between
exported CSVs and embedded records. `load_model(..., require_training_bundle=True)`
requires this complete contract. Bare Python `save_model` and unmarked legacy
models remain standalone contracts; they cannot establish completed CLI training.
Legacy SHAP exports without grid/run identity remain independently verifiable,
but new map ingestion requires a new export with explicit identity. Preserved
historical artifacts are never relabelled or silently rewritten.

Bundles use hashes and a final completion marker; they detect interruption,
accidental corruption and incompatible records, and are not cryptographic proof
of authorship. Only load trusted local joblib files. No output directory is
overwritten. A failed publication can leave an incomplete directory; retry in a
new one. Hard-link support, scratch space and matching model dependency versions
are required. RF training currently reads factors in memory. Spatial SHAP/map
processing is windowed; exact Jenks has an explicit unique-value work budget.
COG validation compares stored overview pixels with regenerated NEAREST/AVERAGE
references in tile windows and uses temporary disk proportional to raster size.

## File handoff for TG-24

This is a storage input contract, not a PostGIS implementation or final DB schema.
Importers should validate a complete bundle before transactionally registering it.
Retain original payload hashes and identifiers; do not import an isolated TIFF as
though it carried the entire model/classification/provenance contract.

| Product | Files and interpretation | Validation / relation |
| --- | --- | --- |
| RF training | `model.joblib`, `metadata.json`, `split.csv`, `cohort.csv` | `load_model(..., require_training_bundle=True)`; fitted schema/order/units, source/config hashes, split/cohort/CV, versions and context |
| SHAP spatial | `shap_000.tif`… in `feature_schema` order, `base.tif`, `rf_score.tif`, `valid.tif` | `validate_spatial`; signed grouped phi, class-1 score units; configured float dtype/NoData and exact metric grid; model/split/context/data kind |
| SHAP zones | `zone-summaries.json` | Domain/valid coverage/area, signed means and separate mean absolute grouped importance; zone geometry/CRS/rasterization and source provenance in metadata |
| Direct RF scores | `rf_score.tif`, `valid.tif`, `metadata.json` | Completed `rf_score` source; same model/split/schema, class-1 output space, source hashes, mask and grid/context; no SHAP implied |
| Susceptibility maps | `rf_score.tif`, `classes.tif`, `valid.tif` | `verify_maps`; lossless tiled COGs; score float32/64, NoData -9999; classes uint8 1–5, NoData 0; valid uint8 0/1, NoData 255 |
| Classification | `breaks.json` | `load_breaks`; six boundaries 0…1, right-closed intervals, Jenks/version/classification ID, training-only fitting IDs/split/model/sources |
| Legend/statistics | `legend.json`, `class-statistics.csv` | All five class names/bounds/inclusion rules/colours, counts, projected m² and shares of valid area; provisional palette |
| Integrity/provenance | `metadata.json`, `manifest.json`, `COMPLETE.json` in each bundle | Hash every payload and manifest; final marker; verify model/split/grid/classification IDs, experiment and source context before import |
| Optional diagnostic | `diagnostic.png` | Labelled preview, not a georeferenced analytical raster or municipal basemap |

Projected area uses pixel count times affine determinant. High/Very high area
share is not observed flood-area capture. Comparisons across cities require an
agreed model/background/valid-domain/class-boundary protocol. Scientific choices,
real accepted labels/masks and TG-23 metrics/stability experiments remain external.
