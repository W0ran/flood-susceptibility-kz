
# Flood Inventory External Validation

## Overview

Taiga: TG-20, TG-76

The preliminary flood inventory covers four cities in Kazakhstan:
Astana, Petropavlovsk, Atyrau, and Uralsk.

Sentinel-1 and supplementary Sentinel-2 observations were used
to identify candidate flooded areas during April 2024.

## Preliminary Results

| City | Candidate flood area (km2) | Flood points | Non-flood points |
|---|---:|---:|---:|
| Astana | 12.0294 | 200 | 200 |
| Petropavlovsk | 100.0692 | 200 | 200 |
| Atyrau | 2.0583 | 182 | 182 |
| Uralsk | 53.6733 | 200 | 200 |
| Total | 167.8302 | 782 | 782 |

The reported areas represent Sentinel-2 MNDWI-based
candidate flood extent, not confirmed official flood areas.

## Petropavlovsk

Flooding of the Ishim River was documented by NASA
and the Ministry of Emergency Situations of Kazakhstan.

Official reports identified flooding near Borki,
Karyernaya Street, and the Khromzavod district.

Independent Planet imagery also documents flooding
in Petropavlovsk during April 2024.

Validation status: flood event confirmed;
pixel-level agreement has not been measured.

Sources:

- https://science.nasa.gov/earth/earth-observatory/spring-floods-sweep-across-central-asia-152689/
- https://www.gov.kz/org/emer/press/news/details/749630?lang=ru
- https://www.bellingcat.com/news/2024/04/19/kazakh-towns-inundated-as-spring-flooding-hits/

## Uralsk

Official emergency reports confirm flooding of
residential garden areas located in river floodplains.

Independent Planet imagery from April 16, 2024,
documents inundation near the Ural River.

Validation status: flood event confirmed;
pixel-level agreement has not been measured.

Sources:

- https://www.gov.kz/org/emer/press/news/details/753475?lang=ru
- https://www.gov.kz/org/emer/press/news/details/749696?lang=ru
- https://www.bellingcat.com/news/2024/04/19/kazakh-towns-inundated-as-spring-flooding-hits/

## Atyrau

Official reports documented flood prevention
and embankment construction during April 2024.

On May 17, 2024, the Ural River water level
exceeded the reported dangerous threshold in Atyrau.

The April observation window may therefore
underrepresent later flood conditions.

The preliminary Sentinel-1 mask showed substantial
spatial noise and requires additional verification.

Validation status: regional flood conditions confirmed;
April candidate flood extent remains unverified.

Sources:

- https://www.gov.kz/org/emer-atyrau/press/news/details/760113?lang=ru
- https://www.gov.kz/memleket/entities/emer-atyrau/press/news/details/772756?lang=ru

## Astana

City authorities reported that the April rise
of the Ishim River did not threaten residential buildings.

Local waterfront inundation was documented,
but widespread flooding within the study area
has not been independently confirmed.

Validation status: candidate flood extent unverified.

Astana samples must not be treated as confirmed
flood labels without additional validation.

Sources:

- https://www.inform.kz/ru/povishenie-vodi-v-reke-esil-prokommentirovali-v-akimate-astani-24c79b
- https://www.gov.kz/org/water/press/news/details/761890?lang=ru

## Limitations

- Sentinel-1 acquisitions were insufficient for
  reliable pre-event and event comparison in three cities.
- Sentinel-2 is a supplementary methodology
  pending team approval.
- Historical reference periods may introduce
  seasonal differences.
- Candidate flood pixels may include temporary
  water bodies unrelated to river flooding.
- No suitable independent georeferenced flood
  reference layer has yet been acquired.
- Quantitative spatial validation remains pending.
- Atyrau has not reached the required 200 points per class.
- Candidate labels are not verified ground truth.

## Conclusion

The available external evidence confirms the
2024 flood events in Petropavlovsk and Uralsk.

The inventory remains preliminary until spatial
validation, methodology approval, and sample
quality assessment are completed.


## Independent Location-Based Validation

Reference: Bellingcat, April 19, 2024.
Independent Planet satellite imagery.

Validation radius: 150 m.
Raster resolution: 30 m.

| Location | Flood | Non-flood | Unknown | Flood share |
|---|---:|---:|---:|---:|
| Podgora | 37 | 2 | 40 | 94.87% |
| Zarechny | 47 | 10 | 23 | 82.46% |
| Pushkin Street | 0 | 78 | 1 | 0.00% |
| Dachnaya districts | 0 | 7 | 71 | 0.00% |
| Kazinsky dachas | 0 | 0 | 77 | N/A |

Flood share is calculated using classified pixels only.

Candidate flooding was detected near two of the five
independently documented locations.

Pushkin Street was not detected despite sufficient
classified coverage.

The two locations in Uralsk had insufficient classified
coverage for a reliable conclusion.

These results indicate limitations in urban flood
detection and optical observation availability.

The location-based assessment does not constitute
a representative accuracy evaluation.

Source:

https://www.bellingcat.com/news/2024/04/19/kazakh-towns-inundated-as-spring-flooding-hits/

## Additional Reference Data

JAXA published ALOS-2 flood proxy maps for Kazakhstan
for April 3, 11, and 13, 2024.

Study area coverage has not yet been verified.

https://sentinel-asia.org/EO/2024/article20240330KZ.html
