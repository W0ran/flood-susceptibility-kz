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

Versions and links were checked on 9.12.2026. "Distribution" is the channel the pipeline actually uses.

| # | Dataset, version | Provider | Distribution used | Type, format | Resolution | Period | Coverage | Licence |
|---|---|---|---|---|---|---|---|---|
| 1 | Copernicus DEM GLO-30 Public, 2021 release ([dataset](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM), [AWS readme](https://copernicus-dem-30m.s3.amazonaws.com/readme.html)) | ESA / Airbus (Copernicus) | AWS open bucket `copernicus-dem-30m` (Registry of Open Data) | Raster, COG GeoTIFF, EPSG:4326, 1°×1° tiles | 1″ N-S; E-W 1.5″ at 50–60° N (≈ 30 m) | radar data 2011–2015 | global except a few unreleased tiles; all four cities covered | Copernicus DEM licence: free for any use, attribution required ([licence](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM)) |
| 2 | ESA WorldCover 10 m 2021 **v200** ([product](https://esa-worldcover.org/en), doi:[10.5281/zenodo.7254221](https://doi.org/10.5281/zenodo.7254221)) | ESA, VITO consortium | AWS open bucket `esa-worldcover`, read by window over HTTP | Raster, COG GeoTIFF, 3°×3° tiles | 10 m (1/12000°) | 2021 | global land | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| 3 | OpenStreetMap ([osm.org](https://www.openstreetmap.org/copyright)) | OSM contributors | [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) (overpass-api.de, kumi.systems mirror) | Vector (lines, polygons), JSON → GeoPackage | ~1–10 m digitising | snapshot at download time | global, completeness varies | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| 4 | SoilGrids **2.0** clay, sand, silt; 0–5, 5–15, 15–30 cm ([SoilGrids](https://www.isric.org/explore/soilgrids), Poggio et al., 2021) | ISRIC | [files.isric.org/soilgrids/latest](https://files.isric.org/soilgrids/latest/data/) VRT over HTTP | Raster, VRT/GeoTIFF, Interrupted Goode Homolosine | 250 m (stored at 0.0025°) | modelled, released 2020 | global land | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| 5 | **TerraClimate v1.1**, 1950–present aggregation (doi:[10.5281/zenodo.23961197](https://doi.org/10.5281/zenodo.23961197), [product](https://www.climatologylab.org/terraclimate.html)) | Climatology Lab, UC Merced / Univ. of Idaho (Abatzoglou et al.) | THREDDS / OPeNDAP `https://thredds.northwestknowledge.net` `agg_terraclimate_{ppt,swe}_1950_CurrentYear_GLOBE.nc` | Raster, NetCDF, monthly | 1/30° (≈ 4 km; ≈ 2.1 × 3.7 km at 55° N) | 1950–present (2024 used) | global land, 56.5° S – 81.5° N | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (v1.1; the legacy 1958 product was CC0) |
| 6 | Sentinel-1 GRD IW, VV/VH | ESA (Copernicus) | Google Earth Engine `COPERNICUS/S1_GRD`; Planetary Computer `sentinel-1-grd` for checks | Raster, backscatter (σ⁰, dB) | 10 m pixel spacing; ≈ 20 × 22 m physical resolution | Aug 2023 – May 2024 | **Kulsary, Atyrau: 5–9 images in spring 2024; Petropavl: 1 (17.04); Oral: 0** (checked 9.12) | Copernicus Sentinel data legal notice: free and open, attribution required |
| 7 | JRC Global Surface Water **v1.4** (Pekel et al., 2016) | EC JRC | Earth Engine `JRC/GSW1_4/GlobalSurfaceWater` | Raster | 30 m | 1984–2021 | global | free, attribution required ([terms](https://global-surface-water.appspot.com/)) |
| 8 | Copernicus EMS **Global Flood Monitoring (GFM)** observed flood extent ([portal](https://portal.gfm.eodc.eu/), [user manual](https://extwiki.eodc.eu/GFM/PUM)) | Copernicus EMS / JRC, run by EODC | GFM API, per-scene products; Equi7 tile E015N054T3 | Raster GeoTIFF (flood, observed water, reference water, exclusion, uncertainty) + GeoJSON | 20 m | spring 2024 (25.03–15.05) | **Kulsary: 9 scenes, Atyrau: 16; Petropavl and Oral: none for 2023–2024** | Copernicus EMS, free and open, attribution required |
| 9 | JRC global river flood hazard maps **v2.1.2** ([README](https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/flood_hazard/README.txt), [collection](https://data.jrc.ec.europa.eu/collection/id-0054)) | EC JRC / CEMS GloFAS | JRC FTP or Earth Engine `JRC/CEMS_GLOFAS/FloodHazard/v2_1` | Raster GeoTIFF, water depth for 7 return periods | 3″ (≈ 90 m) | return periods 10–500 y | global land | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (README, A02) |
| 10 | WRI Aqueduct Floods hazard maps **v2** ([dataset](https://www.wri.org/data/aqueduct-floods-hazard-maps)) | WRI with Deltares, VU Amsterdam, Utrecht Univ., PBL | Earth Engine `WRI/Aqueduct_Flood_Hazard_Maps/V2` or WRI download | Raster, inundation depth | 30″ (≈ 1 km) | baseline 2010 and 2030/2050/2080 scenarios | global | [CC BY 4.0](https://www.wri.org/aqueduct/faq) |

Datasets 1–5 are collected by the pipeline (TG-18). Datasets 6–8 give the flood inventory (TG-20); GFM is the reference and the fallback labels. Datasets 9–10 are baselines in TG-58.

**MVP cities (9.12):** Petropavl, Kulsary and Atyrau. Oral follows in January. For Petropavl the 2024 labels need sources other than Sentinel-1 (ALOS-2 maps of Sentinel Asia, Sentinel-2/Landsat on clear days, the single Sentinel-1 scene of 17.04); this is being worked out in TG-20.

### Volume

| Dataset | Volume per city | Status |
|---|---|---|
| Copernicus DEM, WorldCover, SoilGrids, TerraClimate | estimated, see section 3 | not downloaded yet |
| OpenStreetMap | TBD (depends on the number of buildings) | not downloaded yet |
| GFM, spring 2024 | Kulsary 9 files, Atyrau 16 files, 380 MB in total (one 300 km tile per scene, shared by both cities) | **downloaded 9.12.2026**, SHA-256 in `data/raw/gfm/MANIFEST.csv` (outside Git) |
| Sentinel-1, GSW | processed in Earth Engine, only masks are exported; TBD | TG-20 |
| JRC hazard maps, Aqueduct | TBD | TG-58 |

### How each dataset is used

| Dataset | Layer(s) in the pipeline | Factor(s) it gives (TG-19) |
|---|---|---|
| Copernicus DEM | `dem.tif` | elevation, slope, curvature, TWI, flow accumulation, HAND |
| ESA WorldCover | `worldcover.tif` | land cover class, share of built-up area |
| OpenStreetMap | `osm.gpkg`: `rivers`, `water`, `buildings` | distance to river, drainage density; buildings for exposure statistics |
| SoilGrids | `soil_{clay,sand,silt}_{0_5,5_15,15_30}cm.tif` | soil texture (clay share → infiltration) |
| TerraClimate v1.1 | `climate_ppt_annual.tif` (mm/year, mean of the 1991–2020 monthly sums), `climate_swe_march.tif` (mm, mean of the 30 Marches 1991–2020), `climate_swe_march_2024.tif` (mm, March 2024) | mean annual precipitation, typical snow before melt; 2024 snow for discussion |
| Sentinel-1 | flood masks (TG-20) | candidate labels: flooded / not flooded in spring 2024 |
| GFM | `ENSEMBLE_FLOOD`, `REFERENCE_WATER`, `EXCLAYER` per scene | reference for our masks; fallback labels; exclusion mask = "radar cannot see", not "not flooded" |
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
- Some raw files are already transformed when stored: WorldCover is a mosaic cropped to the bbox, SoilGrids is warped from Homolosine to WGS 84 at 0.0025°, TerraClimate layers are aggregates (annual and March means), OSM is reduced to three layers. "Raw" means "before the common 30 m grid".
- If one source fails, the others still run and the failed source is reported at the end.
- `python -m pytest -m network` checks that every server answers before a long run.

What each download path guarantees (after the review of PR #17):

| Path | Used by | Written how | Retries | A broken file left by an interrupted run |
|---|---|---|---|---|
| `http.download_file` | DEM tiles (`download_dem.py`, PR #14 uses its own loop) | `.part` file, renamed when complete | 3 tries on connection errors, 429 and 5xx; 404 stops | removed |
| `publish.write_raster` | WorldCover, SoilGrids, TerraClimate, DEM mosaic, `align` | temporary file in the same folder → closed → opened and read → `os.replace` | GDAL retries for SoilGrids (`max_retry=3`); none for WorldCover and OPeNDAP | not trusted: a cached raster is used only if it opens and its first and last blocks can be read, otherwise it is fetched again |
| `osm.fetch` | OpenStreetMap | JSON cache and GeoPackage written through a temporary file | next mirror on any error | an answer with a runtime-error remark or without `elements` is rejected and never cached |
| `align` | all rasters | as `write_raster` | — | a cached aligned file is reused only if its CRS, transform, size, dtype and NoData match the current grid |

Limits: there is no resume of large downloads, no back-off for Overpass, and the OPeNDAP read of TerraClimate has no retry of its own.

**Dates.** The date at the top of [data-inventory.md](data-inventory.md) is the date the table was generated, not when the data was obtained. Acquisition dates are recorded by the `download` step itself in `data/raw/<city>/provenance.json` (UTC time, files, source version) at the moment a source is fetched; the inventory shows them per file and writes "not recorded" where there is no record. File modification times are never used as acquisition dates. GFM files were downloaded outside the pipeline; their dates and checksums are in `data/raw/gfm/MANIFEST.csv`.

## 5. Data quality and limitations

| Dataset | Known limitations | How we deal with it |
|---|---|---|
| Copernicus DEM | A surface model: buildings and trees raise heights in cities; vertical error of a few metres in flat terrain, which is exactly where floods happen | HAND and relative elevation instead of absolute height; compare with the Sentinel-1 flood extents |
| ESA WorldCover | Overall accuracy 76.7% (validation report); built-up and grassland can be confused at the urban edge; land cover of 2021, not 2024 | Built-up share in a neighbourhood instead of single cells; class merging if needed |
| OpenStreetMap | Completeness differs between cities (small rivers, buildings in Kulsary may be missing) | Count features per city in the inventory; cross-check rivers with the DEM drainage network |
| SoilGrids | Model predictions at 250 m with large uncertainty, smoother than real soils | Treated as a weak factor; tested whether it adds anything (SHAP, ablation) |
| TerraClimate v1.1 | ~4 km cells: almost constant inside one city; resampling to 30 m does not add detail | Used for comparing cities, not for differences inside a city |
| SoilGrids, TerraClimate (general) | Resampled to the 30 m grid only to stack layers; the information content stays at 250 m and 4 km | Stated in the report next to every map of these factors |
| Sentinel-1 | Radar does not see water under trees or between tall buildings; wind and wet snow can look like water or hide it. **In spring 2024 northern Kazakhstan was almost not imaged** (Petropavl 1 scene, Oral 0), after the failure of Sentinel-1B | Change detection against a dry reference; permanent water removed; masks checked against GFM and reports (TG-20); other sources for Petropavl; masks are candidate labels until checked |
| GFM | Same radar limits; one whole 300 km tile per scene; exclusion mask marks where radar cannot decide | Clip to the AOI; exclusion pixels are not used as "not flooded" |
| JRC hazard maps, Aqueduct | Modelled, coarse (90 m, 1 km), without local flood defences | Used only as baselines, not as truth |

General rules: all layers are checked by tests for CRS, resolution, nodata and value ranges (TG-19, #73); no value is filled in silently, missing data stays nodata.

## 6. Privacy, ethics and licences

- **Only open data is used.** All datasets are published under open licences that allow academic use; the required attributions are listed below and will appear on the web map and in the report.
- **No data about people is collected on purpose.** The project does not collect names, phone numbers or locations of individuals.
- **OpenStreetMap: raw cache vs. derived layers.** The Overpass query asks for all tags with geometry (`out tags geom`), so the raw JSON cache in `data/raw/_tiles/` keeps every tag of the selected objects, which can include address tags of buildings (`addr:street`, `addr:housenumber`) and names of objects. The cache is outside Git and is used only to rebuild the layers. The derived `osm.gpkg` keeps a minimal set: `rivers` — `osm_id`, `waterway`, `name`; `water` — `osm_id`, `water`, `name`; `buildings` — `osm_id`, `building` (type only, no address). Address tags of a building describe a public map object, not a person, but they are still not copied into derived data or into the report.
- **Survey.** The user survey (TG-6) is published in the repository only as aggregated percentages; individual answers are not.
- **Address search** (FR4) will send the typed address to a geocoder and is not stored.
- **Responsible use of results.** A susceptibility map is a model estimate, not an official flood zone or a forecast. The web map and the report say so, so that residents do not take it as a guarantee of safety or danger.
- **No secrets in Git.** Earth Engine credentials and any API keys stay in local environment variables, never in the repository.

### Required attributions

- Copernicus DEM: © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018, provided under COPERNICUS by the European Union and ESA; all rights reserved.
- ESA WorldCover: © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium. Zanaga et al. (2022), doi:10.5281/zenodo.7254221.
- OpenStreetMap: © OpenStreetMap contributors, available under the Open Database License.
- SoilGrids: Poggio et al. (2021), SOIL 7, 217–240, doi:10.5194/soil-7-217-2021. CC BY 4.0.
- TerraClimate v1.1: Abatzoglou, J.T., Hegewisch, K.C., Yin, C., Kalashnikov, D.A. (2026), TerraClimate v1.1, Scientific Data; data doi:10.5281/zenodo.23961197. CC BY 4.0. Original method: Abatzoglou et al. (2018), Scientific Data 5, 170191, doi:10.1038/sdata.2017.191.
- Copernicus GFM: Contains modified Copernicus Emergency Management Service information (2024), Global Flood Monitoring.
- JRC flood hazard maps: Baugh et al., Global river flood hazard maps v2.1, European Commission JRC, ODbL 1.0.
- WRI Aqueduct Floods: "Source: WRI Aqueduct, accessed on <date>", aqueduct.wri.org. CC BY 4.0.
- Sentinel-1: Contains modified Copernicus Sentinel data (2023–2024).
- JRC Global Surface Water: Pekel et al. (2016), Nature 540, 418–422.
