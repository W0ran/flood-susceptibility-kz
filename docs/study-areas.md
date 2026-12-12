# Study areas (AOI)

Taiga: #51 «Границы зон исследования (AOI) для 4 городов».

## Cities

We study cities that were flooded in spring 2024. Astana was a candidate at pre-defense 1 but was dropped: it was not among the cities hit hardest in 2024, so it gives little observed flood extent to train and check the model on. More cities across Kazakhstan can be added later by adding an entry to [`config/cities.yaml`](../config/cities.yaml).

| City | Region | River(s) | Role | UTM zone |
|---|---|---|---|---|
| Petropavl | North Kazakhstan | Esil (Ishim) | **MVP city**: first end-to-end run (TG-54) | 42N (EPSG:32642) |
| Oral (Uralsk) | West Kazakhstan | Zhaiyk (Ural), Shagan, Derkul | Comparison | 39N (EPSG:32639) |
| Kulsary | Atyrau | Zhem (Emba) | Comparison, small town | 40N (EPSG:32640) |
| Atyrau | Atyrau | Zhaiyk (Ural) | Comparison, Caspian lowland | 39N (EPSG:32639) |

## Two areas per city

| Area | Built as | Used for |
|---|---|---|
| **Analysis** | urban bbox + 5 km (Kulsary: + 12 km) | sampling flood / non-flood points, maps, statistics per city |
| **Processing** | urban bbox + 20 km | downloading data and computing terrain and hydrology factors |

Why two areas:

- **Analysis area.** Floods reach a city from its floodplain, so the area must include the river and the low ground next to the built-up area, not only the city limits. 5 km covers the floodplain around Petropavl, Oral and Atyrau. In Kulsary the Zhem (Emba) runs about 11 km from the town, so its analysis area is 12 km wide to include the river.
- **Processing area.** Flow accumulation, drainage density and HAND depend on terrain upstream. If they were computed only inside the analysis area, rivers would be cut at its edge and values near the border would be wrong. The wider processing area is computed first and then cropped.

The urban bbox is a rectangle around the built-up area. Buffers are made in metres in each city's UTM zone (so «5 km» means the same everywhere) and the result is stored in WGS 84. We use simple rounded rectangles instead of administrative boundaries: they are easy to reproduce, do not change when boundaries change, and the same rule works for any new city.

## Sizes

| City | Analysis area, km² | Processing area, km² | Processing extent (W, S, E, N) |
|---|---|---|---|
| Petropavl | 1 122.5 | 3 729.5 | 68.70, 54.57, 69.65, 55.17 |
| Oral | 1 200.2 | 3 874.8 | 50.92, 50.95, 51.82, 51.56 |
| Kulsary | 975.1 | 2 069.3 | 53.69, 46.74, 54.35, 47.17 |
| Atyrau | 1 341.7 | 4 133.3 | 51.44, 46.83, 52.35, 47.41 |

## Files

| File | Content |
|---|---|
| [`data/aoi/aoi.geojson`](../data/aoi/aoi.geojson) | All 8 areas, WGS 84, readable on GitHub |
| `data/aoi/aoi.gpkg` | The same, layer `aoi`, for QGIS |

Attributes: `city`, `name_en`, `name_ru`, `name_kk`, `region`, `rivers`, `kind` (analysis / processing), `buffer_km`, `utm_epsg`, `area_km2`.

Rebuild after changing `config/cities.yaml`:

```bash
python -m pipeline aoi --city all
```

A test (`tests/pipeline/test_aoi.py`) fails if the committed files do not match the config.

## Open points

- **Kulsary check (review of PR #16).** The urban bbox `[53.95, 46.92, 54.09, 46.99]` is an approximate starting extent around the town centre (46.95° N, 54.02° E), not a town boundary. In the review of PR #16 it was compared with the OpenStreetMap town outline (`place=town`, Kulsary) by an overlay in GeoPandas and on a satellite basemap in the browser: about 8.5 km² of the OSM outline lies outside the bbox, but the whole outline is inside the 12 km analysis area. A manual inspection in QGIS has not been done yet.
- TG-51 asked for four polygons; there are eight (an analysis and a processing area per city), see "Two areas per city" above.
- The 2024 flood extents (TG-20) may show water outside an analysis area. If so, the buffer for that city is widened in the config and the files are rebuilt.
