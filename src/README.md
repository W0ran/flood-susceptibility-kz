### src

## `pipeline/` – data pipeline

One command per step, run for one city or for all of them:

```bash
python -m pipeline <step> --city petropavl
python -m pipeline <step> --city all
```

| Step | What it does | Output | Taiga |
|---|---|---|---|
| `info` | Prints the city, its UTM zone and grid size | — | TG-52 |
| `aoi` | Builds study areas (analysis and processing extents) | `data/aoi/` | TG-51 |
| `download` | Downloads open data for the processing extent | `data/raw/<city>/` | TG-18 |
| `align` | Clips every layer to the processing extent and resamples it to the common 30 m UTM grid (the "clip" step of TG-52) | `data/interim/<city>/` | TG-18 |
| `catalog` | Lists downloaded files with size, CRS and resolution | `docs/data-inventory.md` | TG-53 |
| `factors` | Factor rasters: terrain, drainage, land use | `data/processed/<city>/` | TG-19 |
| `inventory` | Flood / non-flood points from Sentinel-1 (2024) | `data/processed/<city>/` | TG-20 |
| `dataset` | Point table with factor values for the models | `data/processed/<city>/` | TG-54 |

A step that is not written yet stops with a message naming its Taiga task.

Shared rules:

- **Common grid.** Every raster of a city uses the same UTM zone (WGS 84), 30 m cells and edges snapped to multiples of 30 m (`pipeline.grid`). Layers can then be stacked cell by cell.
- **Config, not code.** Cities, buffers, dates and the grid live in `config/cities.yaml`.
- **Large data stays out of Git.** `data/raw`, `data/interim` and `data/processed` are ignored.

## Planned modules

- `model/` – AHP, Frequency Ratio and Random Forest models, SHAP explanations
- `api/` – FastAPI service: map tiles, explanations, city comparison, export
- `web/` – React + Leaflet client

TG-20 integration reuses `flood_inventory.py` and `flood_optical.py` through `pipeline.inventory`.
