# TG-20: Atyrau SAR / optical diagnostic findings

Date: 8 December 2026. This is a diagnostic report, not acceptance of flood labels.
The calculations were resumed from cached results after an execution limit.
Neither pilot01 nor pilot02 was modified. No SAR or Sentinel-2 masks were
recomputed during the resumed work. New PNG rendering used the saved arrays.

## Scope and provenance

- Pilot: `data/processed/atyrau/inventory/atyrau-s1-20261207-pilot02/`.
- Diagnostic root: `data/processed/atyrau/diagnostics/20261208-sar-optical-01/`.
- Shared city source: `config/cities.yaml` from stack commit
  `6b41bece5b47f07dcece997d53dfd062a0eee406`.
- Same analysis AOI, EPSG:32639, 30 m, transform
  `[30,0,532860,0,-30,5251620]`, processing shape 2176 x 2348.
- Reference `[2023-08-01,2023-10-15)`, event `[2024-04-10,2024-05-20)`.
- End dates are exclusive. No thresholds were changed or fitted to sample counts.
- Earlier SAR reference/event-window sensitivity was not repeated.

## Is there a technical SAR error?

No sign reversal, dB/linear-unit confusion, arithmetic defect or aggregation
implementation error was found in the checked calculation.

`COPERNICUS/S1_GRD` VH is calibrated backscatter in dB, as documented by the
[official EE catalogue](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S1_GRD).
The unchanged rule is:

```
reference_dB - event_dB >= 3 AND event_dB <= -18
```

The first inequality is a backscatter decrease. With `dB = 10 log10(power)`,
it is equivalent to `event_power/reference_power <= 10^(-3/10)`, approximately
0.501187; the absolute threshold corresponds to power <= 0.01584893.
Subtraction in dB is a logarithm of a power ratio, not subtraction of linear
power and not division of dB values.

The experiment sampled 287 diagnostic locations (40 per stratum plus seven
control centers). The same raw scene in GRD and GRD_FLOAT agreed after
`10*log10(power)` to maximum absolute error 7.11e-15 dB. All 287 locations gave
identical decisions in the dB and equivalent power formulations and agreed
with the saved pilot labels. These are implementation checks, not ground-truth
accuracy checks. See `signal_samples.geojson`, `signal_evidence.json`.

## What produces 693.6201 km2?

Every individual scene detection was reconstructed from the exact pilot scene
IDs. Their union exactly reproduces all pilot02 candidate pixels.

| Date | Track | Valid area km2 | Candidate area km2 |
|---|---|---:|---:|
| Apr 11 | D108 | 1331.8191 | 324.6966 |
| Apr 12 | A130 | 707.3973 | 129.6351 |
| Apr 19 | A57 | 1331.8191 | 111.2211 |
| Apr 23 | D108 | 1331.8191 | 141.4602 |
| Apr 24 | A130 | 707.3973 | 44.8740 |
| May 1 | A57 | 1331.8191 | 184.8978 |
| May 5 | D108 | 1331.8191 | 244.0818 |
| May 6 | A130 | 707.3973 | 68.4009 |
| May 13 | A57 | 1331.8191 | 98.0109 |
| May 17 | D108 | 1331.8191 | 121.4298 |
| May 18 | A130 | 707.3973 | 49.2795 |

Track unions are A57 291.6909 km2, A130 213.0579 km2 and D108 533.9034 km2.
They overlap and must not be summed. The final union is 2.1362 times the
largest individual-scene detection. Of the final 693.6201 km2:

- 336.1221 km2 (48.46%) occurs on exactly one of 11 scenes;
- 357.4980 km2 occurs on two or more scenes;
- 284.8104 km2 occurs on two or more tracks;
- all candidates have support from at least two tracks, but 408.8097 km2
  was detected on only one of those tracks.

Thus the union preserves isolated/short-lived changes even when later or other
track observations do not detect them. It is an intentional method definition,
not a coding bug. Changing union/repeat requirements requires scientific approval.
Full per-date unique contributions are in `sar_summary.json`.

## Land-surface context and potential false detections

ESA WorldCover v200 (2021) is used only as older diagnostic context, not as a
2024 land-use truth or a TG-18/TG-19 factor output. Its class distributions are:

| Context | AOI area km2 | SAR candidates km2 | SAR candidates with zero optical water days and >=3 clear days km2 |
|---|---:|---:|---:|
| Grassland | 1007.2152 | 550.3239 | 520.0452 |
| Bare / sparse | 45.1287 | 29.5299 | 24.3927 |
| Cropland | 22.8312 | 15.8418 | 14.2164 |
| Built-up | 122.7240 | 18.9072 | 18.8010 |
| Wetland | 88.0479 | 55.0197 | 32.7807 |

The dominant contribution is grassland, not cropland alone. Across all classes,
627.3963 km2 of SAR candidates has at least three clear optical observation
days with no optical-water detections during the event window.

In the stratified diagnostic SAR-only samples, median reference VH was
-25.16 dB for grassland, -23.18 dB for bare/sparse and -21.88 dB for cropland.
The reference was already below -18 dB in respectively 40/40, 34/40 and 35/40
samples. Median strongest drops were 5.17, 4.75 and 5.49 dB. Consequently the
absolute -18 dB gate does not discriminate these already-dark surfaces from
water; ordinary changes satisfying the change gate are retained by the union.
The sample is intentionally stratified and does not estimate false-positive rate.

PNG controls show extensive SAR candidates over optically non-water surfaces
and visible seasonal vegetation/field changes. Very dark backscatter is
consistent with water look-alikes and seasonal surface changes; it does not
establish their physical cause for every pixel. Wet-soil contribution cannot be
isolated from these measurements: composite NDMI is not a calibrated soil-moisture
measurement. No claim is made that all SAR-only pixels are proven false floods.

Such ambiguities are documented in the
[JRC Global Flood Monitoring review](https://publications.jrc.ec.europa.eu/repository/bitstream/JRC119812/global_flood_monitoring.pdf)
and [GFM recommendations](https://extwiki.eodc.eu/GFM/PUM/Recommendations).
No bare-land exclusion, confidence cutoff or threshold adjustment was applied.

## Comparable optical experiment

The primary optical variant uses exactly the SAR reference/event intervals.
The existing detector is reused without changing MNDWI >=0.15, NDVI <=0.25,
minimum two water days or minimum eight connected pixels.

Explicit reference policy: at least two valid SCL-classified days, zero water
days, dry/valid >=0.8. Valid SCL is 4/5/6; dry requires MNDWI <=0 and SCL 4/5.
Reference intervals are merged within a group; this experiment uses one group.
Production approval of a reference policy remains a separate team decision.
The summer/autumn reference is temporally comparable with SAR but seasonally
different from spring: vegetation, wet soil and recurrent temporary water can
change. Optical is not independent ground truth.

| Reference | Event | Candidate km2 | Valid km2 | Unknown inside AOI km2 | SAR IoU on that variant's common valid domain |
|---|---|---:|---:|---:|---:|
| Aug-Oct 2023 | Apr 10-May 20 | 23.3703 | 1214.6544 | 127.0836 | 0.0344912 |
| March 2024 | Apr 10-May 20 | 8.3556 | 1153.9278 | 187.8102 | 0.0123929 |
| Aug-Oct 2023 | Apr 1-May 1 | 21.6927 | 1242.3789 | 99.3591 | 0.0308736 |

These rows have different valid domains. On the fixed intersection valid in
both the old saved optical mask and the new primary optical mask (629.6328 km2),
IoU changes only from 0.0059184 to 0.0081916. The larger headline change from
0.0062172 to 0.0344912 also reflects a different spatial domain and cannot be
attributed entirely to better temporal alignment. On the common valid domain
of all three new variants, the two reference policies agree on labels; their
different whole-AOI results largely reflect eligibility/coverage changes.

The primary variant has 31 reference scenes / 30 mosaicked days and 16 event
scenes / 16 mosaicked days. At individual pixels, clear-day median is 20 in the
reference and 9 during the event (event range 0-12). Cloud/invalid observations
remain excluded. Only 7.1622 km2 has no clear event observation at all, so clouds
alone cannot explain the SAR/optical disagreement.

Gate accounting for the unchanged optical detector:

- Any event water day before reference/permanent filters: 75.9771 km2.
- At least two event water days before those filters: 49.2615 km2.
- Exactly one water day on eligible non-permanent pixels: 23.5890 km2.
- Two-plus water days on eligible non-permanent pixels before component filter:
  26.3817 km2; final output: 23.3703 km2.
- Repeated water excluded by dry-reference policy: 13.5747 km2.
- Repeated water excluded by permanent-water policy: 9.3051 km2.

JRC seasonality==12 excludes 9.9189 km2 for SAR; adding occurrence>=90 for the
existing optical policy excludes 9.9531 km2, an extra 0.0342 km2. Only 0.0333 km2
of SAR candidates lies in this extra exclusion. The difference between these
permanent-water policies is therefore negligible for the large disagreement.

On the primary common valid domain (1214.6544 km2), 21.1977 km2 is candidate in
both methods, 591.2118 km2 is SAR-only and 2.1726 km2 optical-only. Agreement
metrics are not accuracy, precision or recall against ground truth.

## PNG materials and visual limits

Overview PNGs are in `figures_reviewed/`; final control panels are in
`controls_readable/`. There are SAR and optical maps, agreement/disagreement,
SAR recurrence, optical observation counts, overview of seven control sites,
and before/event RGB panels. Maps include projected coordinates, north arrows,
scale bars and class legends. RGB is a clear-pixel median composite, not a
single acquisition or proof that no short-lived flooding occurred between dates.
River centerlines are approximate HydroSHEDS context; permanent water is JRC.
Control sites are automatically selected diagnostic strata, not a representative
independent validation sample. QGIS review was not performed.

## Reproduction without repeating downloaded satellite work

After setting `PYTHONPATH=src`, the diagnostic modules are explicit utilities:

- `pipeline.inventory_diagnostics`: initialization and individually invoked
  SAR, optical or context export phases; existing outputs are never overwritten.
- `pipeline.inventory_diagnostic_analysis`: offline counting and domain comparisons.
- `pipeline.inventory_diagnostic_evidence`: small stratified operand/unit checks.
- `pipeline.inventory_diagnostic_maps`: offline PNG rendering from cached arrays.

Do not rerun export phases when their saved outputs and hashes are valid.
Use a new output directory if an intentionally different experiment is approved.

## Decisions and remaining scientific work

Independent code corrections completed: exact-grid/no-overwrite contracts,
canonical configuration compatibility, diagnostic provenance, masking tests and
readable maps. No scientific decision was silently applied.

Team agreement is needed for temporal aggregation/persistence, treatment of
water-look-alike surfaces, optical reference policy, use of GFM reference labels,
likelihood cutoffs and quantitative acceptance against suitable independent data.
GFM is also Sentinel-1-based; it cannot make SAR-versus-SAR agreement an
independent ground validation. See [GFM availability report](tg20-gfm-availability.md).
