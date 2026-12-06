
# Flood Inventory Pipeline

## Objective

Generate preliminary flood and non-flood labels for
flood susceptibility modelling in Kazakhstan.

Taiga: TG-20, TG-76, TG-77.

## Study Areas

- Astana
- Petropavlovsk
- Atyrau
- Uralsk

Study area bounding boxes are loaded from
src/pipeline/config.example.yaml.

## Data Sources

| Dataset | Purpose |
|---|---|
| Sentinel-1 GRD | Radar-based flood detection |
| Sentinel-2 SR Harmonized | Optical flood detection |
| JRC Global Surface Water | Permanent water exclusion |
| Planet imagery | Independent qualitative validation |

## Sentinel-1 Methodology

Dataset: COPERNICUS/S1_GRD.

- Acquisition mode: IW
- Polarization: VH
- Source resolution: 10 m
- Output resolution: 30 m
- Reference period: March 1-24, 2024
- Flood period: April 1-30, 2024
- Minimum backscatter decrease: 3 dB
- Water backscatter threshold: -18 dB
- Matching orbit direction and relative orbit number
- Permanent water exclusion

Comparable pre-event and event acquisitions were
available for Atyrau.

Sentinel-1 availability was insufficient for the
remaining three cities under the investigated conditions.

The Atyrau radar mask contains substantial potential
false positives and must not be treated as ground truth.

## Supplementary Sentinel-2 Methodology

Dataset: COPERNICUS/S2_SR_HARMONIZED.

The Modified Normalized Difference Water Index is:

MNDWI = (Green - SWIR) / (Green + SWIR)

Classification parameters:

| Parameter | Value |
|---|---:|
| MNDWI threshold | 0.15 |
| Maximum NDVI for water | 0.25 |
| Minimum water observation days | 2 |
| Minimum dry observation days | 3 |
| Minimum connected flood pixels | 8 |
| Output resolution | 30 m |

Clouds, snow, permanent water and ambiguous
observations are excluded.

Atyrau uses March 2024 as its reference period.

Astana, Petropavlovsk and Uralsk use historical
April 2022, April 2023 and summer 2023 observations.

Historical reference imagery may introduce seasonal
differences and is not equivalent to an immediate
pre-event observation.

## Spatial Sampling

Balanced candidate labels are generated using
randomized and sparse-first spatial sampling.

| Parameter | Value |
|---|---:|
| Flood samples per city | 200 |
| Non-flood samples per city | 200 |
| Minimum sample distance | 120 m |
| Spatial block size | 1000 m |
| Random seed | 42 |

Spatial block identifiers are provided for subsequent
group-based training and testing.

Actual train/test splitting is a downstream task.

## Results

| City | Candidate flood area (km2) | Points | Blocks |
|---|---:|---:|---:|
| Astana | 12.0294 | 400 | 230 |
| Petropavlovsk | 100.0692 | 400 | 265 |
| Atyrau | 2.0583 | 400 | 211 |
| Uralsk | 53.6733 | 400 | 250 |
| Total | 167.8302 | 1600 | 956 |

The results in this table are derived from the
supplementary Sentinel-2 pipeline.

## Output Files

Generated files are stored under:

- data/processed/flood_inventory/
- data/processed/flood_inventory_optical/

Each successfully processed city contains:

- flood_mask.tif
- training_points.csv
- metadata.json

Raster classes:

- 0: No flood detected
- 1: Candidate flood
- 255: Unknown or excluded

CSV columns:

- city
- longitude
- latitude
- label
- block_id

## Execution

Install dependencies from requirements.txt.

Authenticate Google Earth Engine and use a registered
Earth Engine Cloud project.

Sentinel-1:

    python -m src.pipeline.flood_inventory --city atyrau --project PROJECT_ID

Sentinel-2:

    python -m src.pipeline.flood_optical --city all --project PROJECT_ID

## Testing

    python -m pytest -q
    python -m ruff check .

Eleven automated tests passed.

All generated optical sample sets were checked for
class balance, raster consistency, spatial block
identifiers and minimum sample distance.

## External Validation

See docs/flood-validation.md.

The inventory remains preliminary.

The supplementary Sentinel-2 methodology requires
team approval. Independent spatial validation is
incomplete, and the candidate labels must not be
treated as verified ground truth.

The selected thresholds are experimental parameters.

Astana's detected water expansion has not been
independently confirmed as flood extent.

## References

- https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S1_GRD
- https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED
- https://developers.google.com/earth-engine/datasets/catalog/JRC_GSW1_4_GlobalSurfaceWater
- https://sentinel-asia.org/EO/2024/article20240330KZ.html
