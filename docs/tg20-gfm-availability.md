# TG-20: Copernicus GFM archive access and MVP suitability

Checked on 8 December 2026, using only the approved four-city configuration.
No model or own inventory was run for Petropavl, Oral or Kulsary. Only existing
GFM reference files/metadata were retrieved and inspected. GFM is derived from
Sentinel-1 and is not independent terrestrial ground truth.

## Official access and product semantics

- [Official GFM data access](https://extwiki.eodc.eu/GFM/PUM/DataAccess).
- [Current EODC STAC documentation](https://www.docs.eodc.eu/services/stac.html):
  public endpoint `https://catalogue.services.eodc.eu`, collection `GFM`.
- Legacy public endpoint `https://stac.eodc.eu/api/v1` also answered successfully.
- [REST API documentation](https://extwiki.eodc.eu/en/GFM/DataAccess/REST-APIs):
  `https://api.gfm.eodc.eu/v2/`; protected endpoints require a separate GFM token.
  Existing EE authorization is not a GFM account. No token was requested or used.
- [GFM output layers](https://extwiki.eodc.eu/GFM/PUM/Products): Observed Flood
  Extent, monthly Reference Water Mask, Exclusion Mask and Likelihood Values.
- Public asset links point to georeferenced TIFFs at `https://data.eodc.eu/`.

Flood 0 is not automatically a valid negative: GFM can write 0 inside excluded
or reference-water areas. We require flood in {0,1}, exclusion==0,
reference_water==0, valid likelihood in [0,100] and a valid observed footprint.
Reference-water codes 1 and 2 are excluded; 255 always remains unknown. Where
JRC is supplied it is also excluded. No extra confidence cutoff was invented;
its selection requires team agreement. A sequence without observations does
not become an all-dry label map.

## Reproducible saved evidence

All downloaded files are ignored local data under
`data/processed/gfm_audit/20261208/`.

The `*_search.json` files contain exact STAC request URLs and responses for the
configured analysis AOI and event window. `spatially_verified_catalogue.json`
checks intersection in each product's native CRS. `asset_provenance.json`
files record exact source URLs. `inspection.json` and
`atyrau_gfm_comparison.json` record actual raster content, not just metadata.
No request changed an AOI, subscribed a service, sent a message or edited Taiga.

## Archive results by city

| City | Configured event interval, end exclusive | STAC hits | Native tile intersections | What was verified in actual raster data |
|---|---|---:|---:|---|
| Petropavl (MVP) | Apr 5-May 10, 2024 | 0 | 0 catalogue records | Unindexed real Apr 17 scene exists; 100% observed AOI, zero flood pixels |
| Oral | Apr 1-May 5, 2024 | 16 | 13 | All 13 intersecting products are entirely NoData in the AOI |
| Kulsary | Apr 5-May 10, 2024 | 38 | 38 | Representative May 8 scene covers 100% AOI, 2,979 flood pixels on comparison grid |
| Atyrau | Apr 10-May 20, 2024 | 56 | 56 | Two tile pieces of May 17 02:42:46 cover 100% AOI; full four-layer comparison completed |

STAC hit counts are products/tile pieces, not numbers of independent observed
city scenes. Three Oral hits were spurious WGS84 bbox intersections from a North
American tile crossing the dateline. Its native projection places it near
180 degrees longitude. They were rejected. The remaining 13 tile rectangles
intersect Oral, but their actual Sentinel-1 data do not observe the city.
This distinction is why metadata-only coverage claims would be wrong.

No maximum flood union for the full event windows was computed. Kulsary's one
covered product is an access/coverage check, not a final event inventory or proof
that every date has full coverage. Full-period labels require per-observation
quality masking, temporal aggregation and scientific approval.

## Petropavl: minimal real four-layer set

Saved under `petropavl_minimal/`:

- `observed_flood_extent.tif`;
- `likelihood_values.tif`;
- `exclusion_mask.tif`;
- `reference_water_mask.tif`;
- `asset_provenance.json`, `inspection.json`.

Exact actual scene:
`S1A_IW_GRDH_1SDV_20240417T130302_20240417T130337_053474_067D07_43D2`.
Public Observed Flood Extent:

```
https://data.eodc.eu/collections/GFM_LAYERS/flood_extent/AS020M/2024/04/17/ENSEMBLE_FLOOD_20240417T130302_VV_AS020M_E027N057T3.tif
```

The asset was found by combining the actual source-scene acquisition time with
the official product naming convention and the native Equi7 tile. HTTP 200 was
verified by reading the TIFF; it was not accepted merely from a HEAD response.
Both current and legacy STAC returned zero records, including an expanded
March-June search and an exact-acquisition-time global query. The reason for this
catalogue omission is not established. No STAC record does not mean no file or
no observation.

Native rasters are 15000 x 15000, 20 m, EPSG:27703 (Equi7 Asia), uint8, NoData 255.
Observed Flood, Likelihood and Exclusion are actual ZSTD COGs with overviews
[2,4,8,16,32]. The retrieved legacy V04 Reference Water Mask is a georeferenced
LZW TIFF without overviews, not an actual COG despite the generic catalogue
format description.

The April static Reference Water V04 filename spans source observations from
2017-04-02 to 2021-05-01. Its exact URL was identified from a public April 2026
STAC item for the same tile. No 2026 observed-flood data was used. Because the
2024 item is absent from STAC, the exact historical reference version applied
by that 2024 processing run is not proven; this is an additional provenance
limitation, not a silently substituted 2026 flood product.

Statistics below use nearest-neighbor interpretation on the common 30 m grid
and the configured analysis AOI, so counts are comparison-grid counts:

| Quantity | Pixels |
|---|---:|
| Analysis / observed | 1,247,594 / 1,247,594 |
| Observed Flood Extent=1 | **0** |
| Observed Flood Extent=0 | 1,247,594 |
| Exclusion Mask=1 | 415,793 |
| Reference-water code 1 | 48,362 |
| Reference-water code 2 | 675 |
| Potentially usable zero labels before an additional JRC check | 782,764 |
| Potentially usable positive labels | **0** |

Likelihood is zero throughout the observed AOI. These values do not prove the
city was dry during the flood. The absence of positives, known limitations of
SAR and the historical-reference uncertainty prevent treating this one product
as an accepted two-class training inventory. A confidence layer is not ground
truth. Do not sample negatives from the 415,793 excluded pixels.

**MVP conclusion:** GFM data access is technically possible, but the retrieved
2024 Petropavl set is not sufficient to produce both flood and non-flood labels.
It does not currently substantiate the planned GFM fallback by 16 December.
The team needs a confirmed usable positive product/reference for the approved
AOI/dates, clarification of the archive/catalogue anomaly or an agreed alternative
label source. Changing AOI/dates, manufacturing flood pixels or treating excluded
zeros as negatives would not solve the scientific requirement.

## Oral access limitation

The single VH-capable EE scene in the approved window is
`S1A_IW_GRDH_1SDV_20240414T141557_20240414T141632_053431_067B52_917F`.
Direct documented-style Observed Flood URLs derived for both plausible Asia
and Europe Equi7 tiles returned 404. This is not proof that every GFM channel
has no usable Oral data; it is a precise limitation of the public STAC/assets
checked here. The authenticated portal/API may warrant a team follow-up.
No user account or support request was created.

## Atyrau: same-acquisition comparison, not independent validation

A full four-layer set for two native tile pieces was downloaded for
`2024-05-17T02:42:46Z`, the exact source acquisition of pilot D108 on May 17.
Files are in `atyrau_minimal/`; comparison arrays and statistics are in
`atyrau_comparison/` and `atyrau_gfm_comparison.json`.

Two fragments cover 4.2077% and 95.7927% of the AOI, with a small nearest-resampling
edge overlap. Their observed union covers 100%. Native GFM uses 20 m; comparison
uses the exact common 30 m grid with nearest resampling. Downloads interrupted
by network errors were retried; failed partial bytes were not used as rasters.

| Quantity | Result |
|---|---:|
| GFM observed analysis pixels | 1,490,820 (100%) |
| GFM flood candidates | 14,645 = 13.1805 km2 |
| GFM exclusion pixels | 710,680 |
| GFM reference-water codes 1 / 2 | 44,807 / 32,057 |
| Eligible common pixels after all masks incl. JRC | 702,689 = 632.4201 km2 |
| Our SAR candidates on the **same date**, before GFM quality masks | 121.4298 km2 |
| Same-date SAR candidates within GFM exclusion | 55.7928 km2 |
| SAR / GFM candidates on the common eligible domain | 60,842 / 14,645 pixels |
| Intersection candidates | 9,816 pixels |
| IoU | 0.1494724 |
| Dice | 0.2600713 |

This comparison is between a VH-based detector and GFM's VV-based Sentinel-1
ensemble on the same acquisition. It is not the comparison of the 693.6201 km2
multi-date SAR union with a single-date GFM footprint; doing that would mix
time support. No independent accuracy claim is made.

The GFM exclusion mask removes almost half of the analysis domain. Its large
intersection with our candidates supports the need to assess low-sensitivity /
water-look-alike regions. Applying such exclusions to the operational inventory,
choosing likelihood thresholds or adopting GFM labels requires team scientific
agreement. The diagnostic utility `pipeline.gfm_reference.usable_gfm_labels`
keeps all disallowed pixels as 255 and never manufactures labels in missing data.

## Requirements for a defensible GFM label dataset

1. Confirm acquisition dates and actual observed footprint for every product.
2. Pin product/processing/reference versions and preserve source URLs/hashes.
3. Exclude NoData, exclusion pixels, reference/seasonal water and agreed JRC
   permanent-water pixels before assigning either class.
4. Agree likelihood/advisory-flag and temporal-aggregation policies; report
   eligible coverage as well as agreement. Missing observations stay unknown.
5. Confirm both classes exist and validate their quality before balanced sampling.
6. Keep spatial blocks and independent evaluation policy consistent downstream.
7. Describe GFM labels as Sentinel-1-derived reference labels, not ground truth.

TG-16/18/19 remain team dependencies. This access check creates neither factor
rasters nor AHP weights and does not make TG-21 or TG-22 scientifically complete.
