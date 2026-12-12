# Data quality report — MVP cities (12 December 2026)

Taiga: TG-35 (data part), TG-19 (factors), TG-54 (labels). Checks run on the team's
data folder (`Дипломка/data`) with `python -m pytest -m data -v`.

## 1. Result of the checks

| Check | Petropavl | Kulsary | Atyrau | Oral |
|---|---|---|---|---|
| 14 aligned layers on one 30 m UTM grid | ✅ | ✅ | ✅ | ✅ |
| 12 factors on the grid, ≥ 85% valid in the analysis area, values in range | ✅ | ✅ | ✅ | — (January) |
| Land cover codes are WorldCover classes | ✅ | ✅ | ✅ | — |
| VIF < 10 for within-city factors | ✅ | ✅ | ✅ | — |
| Labels 0/1/255 on the grid, enough flood cells, more dry than flood | ✅ | ✅ | ✅ | — |
| SHA-256 of raw data and interim layers (`SHA256SUMS.txt`) | ✅ all files | | | |
| SHA-256 of Sentinel imagery (`SHA256SUMS_imagery.txt`) | ✅ all files | | | |

15 checks: 15 passed, 0 failed.

## 2. Factors (TG-19)

`python -m pipeline factors --city <id>` → `data/processed/<city>/factors/`.

| Factor | Unit | Median in the analysis area: Petropavl / Kulsary / Atyrau |
|---|---|---|
| Elevation | m | 132.5 / −12.2 / −24.5 |
| Slope | deg | 0.52 / 0.43 / 0.30 |
| TWI | ln(m) | 9.41 / 9.52 / 9.89 |
| HAND | m | 1.07 / 0.93 / 0.34 |
| Distance to stream | m | 350 / 325 / 362 |
| Drainage density | km/km² | 0.70 / 0.72 / 0.62 |
| Clay 0–30 cm | g/kg | 298 / 302 / 307 |
| Sand 0–30 cm | g/kg | 386 / 327 / 317 |
| Land cover | WorldCover class | most common: 30 (grassland) everywhere |
| Annual precipitation | mm | 400 / 175 / 167 (city-level) |
| March SWE | mm | 112 / 23 / 23 (city-level) |

**VIF** (20 000 random cells of the analysis area, within-city factors): highest value
1.77 (Petropavl), 1.86 (Kulsary), 1.67 (Atyrau) — no collinearity problem.
TerraClimate layers had VIF 26–79 when included: a ~4 km cell is almost constant inside
one city. They are kept as city-level layers for the comparison between cities and are
not used inside one city.

**Corrections recorded in `factors.json`:**

| | Petropavl | Kulsary | Atyrau |
|---|---|---|---|
| HAND: small negatives set to 0 (raw vs filled DEM) | 10.5% | 7.9% | 11.3% |
| HAND: flow path leaves the grid → height above nearest stream | 5.2% | 4.6% | 12.9% |
| Soil valid share (SoilGrids has no data on water and dense urban cells) | 92% | 97% | 87% |

Streams come from the DEM (contributing area ≥ 1 km²) until OSM rivers are added.

## 3. Flood labels for spring 2024 (TG-54)

Classes: 1 = flood candidate, 0 = not flooded, 255 = unknown (never used as "dry").

| City | Source | Flood, km² | Not flooded, km² | Check |
|---|---|---|---|---|
| Petropavl | Sentinel-2, 6 dates 11.04–06.05 (local files) | 426.6 | 2 722.1 | S-1 17.04 (VV < −18 dB) marks only 6.3% of flood candidates as water |
| Kulsary | Sentinel-2, 12 dates 09.04–09.05 (Planetary Computer) | 419.0 | 2 183.5 | 89% of GFM flood cells and 81% of GFM dry cells agree |
| Kulsary | Copernicus GFM, 9 scenes | 27.9 | 251.6 | most of the area is excluded by GFM (arid, low backscatter) |
| Atyrau | Sentinel-2, 11 dates 12.04–14.05 (Planetary Computer) | 103.8 | 4 249.6 | 69% of GFM flood cells and 98% of GFM dry cells agree |
| Atyrau | Copernicus GFM, 16 scenes | 18.9 | 803.5 | as above |

Rules for Sentinel-2: a date counts where the scene classification is clear (no cloud,
shadow, cirrus or snow); water = MNDWI > 0, NDWI > 0 and NIR < 0.15 (the NIR limit keeps
melting snow out). Flood candidate = water on ≥ 1 clear date; not flooded = clear on ≥ 2
dates and never water. Permanent water (WorldCover class 80) is unknown.

**Decision for the MVP:** Sentinel-2 labels are the main labels in all three cities;
GFM is the independent reference for Kulsary and Atyrau.

## 4. Limitations

- Labels are candidate labels from satellite imagery, not ground truth.
- Petropavl has one Sentinel-1 scene in the flood window, and its agreement with the
  optical water is low (radar under-detects shallow water in vegetation and fields);
  the optical labels are used.
- Permanent water comes from ESA WorldCover 2021 (class 80), not JRC GSW: the JRC hosts
  are not reachable from the team's processing environment.
- Optical water in the Kulsary area includes wet salt flats and meltwater in fields;
  the agreement with GFM is reported, and the model is evaluated on a spatial hold-out.
- Streams are derived from the DEM; OSM rivers are still to be downloaded.
