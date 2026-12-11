### data

Only small files are stored here. Large rasters are created by the pipeline in the folders below, which are ignored by Git.

| Folder | Content | In Git |
|---|---|---|
| `aoi/` | Study areas of the cities (GeoPackage + GeoJSON) | yes |
| `raw/<city>/` | Downloaded layers in their original CRS | no |
| `raw/_tiles/` | Shared caches: DEM tiles, Overpass answers | no |
| `interim/<city>/` | Layers on the common 30 m UTM grid | no |
| `processed/<city>/` | Factors, flood inventory, datasets | no |

Sources, licences and how the data is collected: [`docs/data-catalog.md`](../docs/data-catalog.md). Files that were actually downloaded: [`docs/data-inventory.md`](../docs/data-inventory.md).
