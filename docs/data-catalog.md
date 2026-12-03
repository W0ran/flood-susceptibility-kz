# Data catalog

Taiga: #53 «Каталог данных для отчёта». Covers task 5 of the supervisor («Begin the data collection stage»).

This document describes **what data the project uses, where it comes from, under which licence, how it is collected and what its limits are**. The list of files actually downloaded (sizes, CRS, value ranges) is generated automatically in [data-inventory.md](data-inventory.md).

## 1. What data the project needs

The model predicts flood **susceptibility**: how likely a place is to be flooded given its terrain, drainage and land use. That defines three kinds of data:

| Kind | Why it is needed | Datasets |
|---|---|---|
| **Factors** (inputs) | Describe each 30 m cell: how high, how flat, how close to a river, what covers the ground, what soil | Copernicus DEM, ESA WorldCover, OpenStreetMap, SoilGrids, TerraClimate |
| **Flood inventory** (target) | Where water actually was in spring 2024, to train and test the model | Sentinel-1 SAR, JRC Global Surface Water |
| **Baselines** (comparison) | Existing global flood maps the model must beat | JRC global river flood hazard maps, WRI Aqueduct floods |

Study areas, cities and why they were chosen: [study-areas.md](study-areas.md).

## 2. Datasets

| # | Dataset | Provider | Type, format | Resolution | Period | Licence | Access |
|---|---|---|---|---|---|---|---|
| 1 | Copernicus DEM GLO-30 | ESA / Airbus (Copernicus) | Raster, COG GeoTIFF, EPSG:4326 | 1″ (~30 m) | data 2011–2015, released 2019+ | Free licence for any use, attribution required | AWS open bucket `copernicus-dem-30m` |
| 2 | ESA WorldCover 10 m 2021 v200 | ESA, VITO consortium | Raster, COG GeoTIFF, 3°×3° tiles | 10 m | 2021 | CC BY 4.0 | AWS open bucket `esa-worldcover` |
| 3 | OpenStreetMap | OSM contributors | Vector (lines, polygons) | ~1–10 m | current | ODbL 1.0 | Overpass API |
| 4 | SoilGrids 2.0 (clay, sand, silt; 0–30 cm) | ISRIC | Raster, VRT/GeoTIFF, Homolosine | 250 m | model 2020 | CC BY 4.0 | files.isric.org (WebDAV) |
| 5 | TerraClimate (precipitation, snow water equivalent) | Univ. of Idaho (Abatzoglou et al., 2018) | Raster, NetCDF, monthly | 1/24° (~4 km) | 1958–present | Public domain (CC0) | THREDDS / OPeNDAP |
| 6 | Sentinel-1 GRD, IW mode, VV/VH | ESA (Copernicus) | Raster (radar backscatter) | 10 m | Aug 2023 – May 2024 | Copernicus free and open licence | Google Earth Engine |
| 7 | JRC Global Surface Water | EC JRC (Pekel et al., 2016) | Raster | 30 m | 1984–2021 | Free, attribution required | Google Earth Engine |
| 8 | JRC global river flood hazard maps | EC JRC | Raster | ~90 m (3″) | return periods 10–500 y | Free, attribution required | JRC data catalogue |
| 9 | WRI Aqueduct Floods | World Resources Institute | Raster | ~1 km | baseline + scenarios | CC BY 4.0 | WRI |

Datasets 1–5 are collected by the pipeline now (TG-18). Datasets 6–7 are processed in Earth Engine in TG-20, datasets 8–9 are used in TG-58.

### How each dataset is used

| Dataset | Layer(s) in the pipeline | Factor(s) it gives (TG-19) |
|---|---|---|
| Copernicus DEM | `dem.tif` | elevation, slope, curvature, TWI, flow accumulation, HAND |
| ESA WorldCover | `worldcover.tif` | land cover class, share of built-up area |
| OpenStreetMap | `osm.gpkg`: `rivers`, `water`, `buildings` | distance to river, drainage density; buildings for exposure statistics |
| SoilGrids | `soil_{clay,sand,silt}_{0_5,5_15,15_30}cm.tif` | soil texture (clay share → infiltration) |
| TerraClimate | `climate_ppt_annual.tif`, `climate_swe_march.tif`, `climate_swe_march_2024.tif` | mean annual precipitation, typical snow before melt; 2024 snow for discussion |
| Sentinel-1 | flood masks (TG-20) | target: flooded / not flooded in spring 2024 |
| JRC GSW | permanent water mask | removes rivers and lakes that are always wet from the flood mask |

### Changes after pre-defense 1

- **CHIRPS was replaced by TerraClimate.** CHIRPS covers only 50° S – 50° N; Petropavl (54.9° N) and Oral (51.2° N) lie north of it. TerraClimate is global and also gives snow water equivalent, which matters because floods in these cities are caused by spring snowmelt.
- **Astana was replaced by Kulsary**, a town flooded in 2024 (see [study-areas.md](study-areas.md)).

## 3. Structure and size

All rasters of a city are aligned to **one grid**: WGS 84 / UTM zone of the city, 30 m cells, edges snapped to multiples of 30 m. Expected sizes for the processing areas (float32, before compression):

| City | Grid, cells | One aligned layer | DEM as downloaded | WorldCover as read |
|---|---|---|---|---|
| Petropavl | 2 059 × 2 231 | ≈ 18 MB | ≈ 30 MB | ≈ 83 MB |
| Oral | 2 096 × 2 272 | ≈ 19 MB | ≈ 28 MB | ≈ 79 MB |
| Kulsary | 1 749 × 1 657 | ≈ 12 MB | ≈ 15 MB | ≈ 41 MB |
| Atyrau | 2 348 × 2 176 | ≈ 20 MB | ≈ 28 MB | ≈ 77 MB |

SoilGrids (9 layers) and TerraClimate (3 layers) take under 2 MB per city. With 10 factor layers the aligned stack is roughly 120–200 MB per city, about 0.7 GB for four cities, so raw and processed rasters are kept out of Git (`data/raw`, `data/interim`, `data/processed` are in `.gitignore`); only the small study-area files are committed. Actual sizes after download are listed in [data-inventory.md](data-inventory.md).

Folder layout:

```
data/aoi/                study areas (in Git)
data/raw/<city>/         downloaded layers, original CRS
data/raw/_tiles/         shared caches (DEM tiles, Overpass answers)
data/interim/<city>/     layers on the common 30 m grid
data/processed/<city>/   factors, flood inventory, datasets (TG-19, TG-20, TG-54)
```

## 4. Collection process

Everything is collected by scripts, so any member of the team (or the committee) can repeat it:

```bash
python -m pipeline aoi --city all        # 1. study areas
python -m pipeline download --city all   # 2. open data for every city
python -m pipeline align --city all      # 3. common 30 m grid
python -m pipeline catalog --city all    # 4. regenerate data-inventory.md
```

- Only the area that is needed is read. WorldCover and SoilGrids are cloud-optimized, so GDAL reads just the part of a file that covers the city over HTTP; TerraClimate is read over OPeNDAP the same way.
- Downloads are written to a temporary `.part` file first and renamed when complete, so a broken connection never leaves a corrupt file. Network errors and server errors (429, 5xx) are retried; a missing file (404) stops with a clear message.
- If one source fails, the others still run and the failed source is reported at the end.
- `python -m pytest -m network` checks that every server answers before a long run.
- Dates of downloads are recorded in [data-inventory.md](data-inventory.md).

## 5. Data quality and limitations

| Dataset | Known limitations | How we deal with it |
|---|---|---|
| Copernicus DEM | A surface model: buildings and trees raise heights in cities; vertical error of a few metres in flat terrain, which is exactly where floods happen | HAND and relative elevation instead of absolute height; compare with the Sentinel-1 flood extents |
| ESA WorldCover | Overall accuracy 76.7% (validation report); built-up and grassland can be confused at the urban edge; land cover of 2021, not 2024 | Built-up share in a neighbourhood instead of single cells; class merging if needed |
| OpenStreetMap | Completeness differs between cities (small rivers, buildings in Kulsary may be missing) | Count features per city in the inventory; cross-check rivers with the DEM drainage network |
| SoilGrids | Model predictions at 250 m with large uncertainty, smoother than real soils | Treated as a weak factor; tested whether it adds anything (SHAP, ablation) |
| TerraClimate | ~4 km cells: almost constant inside one city | Used for comparing cities, not for differences inside a city |
| Sentinel-1 | Radar does not see water under trees or between tall buildings; wind and wet snow can look like water or hide it | Change detection against a dry reference; permanent water removed; masks checked against reports (TG-20) |

General rules: all layers are checked by tests for CRS, resolution, nodata and value ranges (TG-19, #73); no value is filled in silently, missing data stays nodata.

## 6. Privacy, ethics and licences

- **Only open data is used.** All datasets are published under open licences that allow academic use; the required attributions are listed below and will appear on the web map and in the report.
- **No personal data.** The project stores no data about people: no names, addresses, phone numbers or locations of individuals. OSM buildings are geometry only. The user survey (TG-6) is published in the repository only as aggregated percentages; individual answers are not.
- **Address search** (FR4) will send the typed address to a geocoder and is not stored.
- **Responsible use of results.** A susceptibility map is a model estimate, not an official flood zone or a forecast. The web map and the report say so, so that residents do not take it as a guarantee of safety or danger.
- **No secrets in Git.** Earth Engine credentials and any API keys stay in local environment variables, never in the repository.

### Required attributions

- Copernicus DEM: © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018, provided under COPERNICUS by the European Union and ESA; all rights reserved.
- ESA WorldCover: © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium. Zanaga et al. (2022), doi:10.5281/zenodo.7254221.
- OpenStreetMap: © OpenStreetMap contributors, available under the Open Database License.
- SoilGrids: Poggio et al. (2021), SOIL 7, 217–240, doi:10.5194/soil-7-217-2021. CC BY 4.0.
- TerraClimate: Abatzoglou et al. (2018), Scientific Data 5, 170191, doi:10.1038/sdata.2017.191.
- Sentinel-1: Contains modified Copernicus Sentinel data (2023–2024).
- JRC Global Surface Water: Pekel et al. (2016), Nature 540, 418–422.
