"""Read-only spatial comparison and local QGIS review assets for a completed pilot."""

from __future__ import annotations

import csv
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from shapely.geometry import box


def read_on_grid(path: Path, grid_source) -> np.ndarray:
    """Categorical reprojection for comparison only; never modify either source."""
    with (
        rasterio.open(path) as src,
        WarpedVRT(
            src,
            crs=grid_source.crs,
            transform=grid_source.transform,
            width=grid_source.width,
            height=grid_source.height,
            resampling=Resampling.nearest,
            nodata=255,
        ) as vrt,
    ):
        return vrt.read(1)


def compare_masks(first: np.ndarray, second: np.ndarray, domain=None, *, pixel_area_m2=900) -> dict:
    if first.shape != second.shape:
        raise ValueError("Masks must share a grid before comparison")
    if domain is None:
        domain = np.ones(first.shape, dtype=bool)
    common = domain & np.isin(first, [0, 1]) & np.isin(second, [0, 1])
    a = (first == 1) & common
    b = (second == 1) & common
    intersection = int(np.count_nonzero(a & b))
    union = int(np.count_nonzero(a | b))
    ca, cb, n = int(a.sum()), int(b.sum()), int(common.sum())
    return {
        "common_valid_pixels": n,
        "first_flood_pixels_on_common": ca,
        "second_flood_pixels_on_common": cb,
        "both_flood_pixels": intersection,
        "first_only_flood_pixels": ca - intersection,
        "second_only_flood_pixels": cb - intersection,
        "common_valid_area_km2": n * pixel_area_m2 / 1e6,
        "intersection_over_union": intersection / union if union else None,
        "dice": 2 * intersection / (ca + cb) if ca + cb else None,
        "label_agreement": float(np.count_nonzero((first == second) & common) / n) if n else None,
        "interpretation": "method agreement, not independent accuracy or validation",
    }


def _qgis_project(folder: Path, crs, bounds) -> None:
    root = ET.Element("qgis", version="3.34.0", projectname="TG-20 Atyrau pilot - NOT ACCEPTED")
    title = ET.SubElement(root, "title")
    title.text = "TG-20 Atyrau real pilot: pending scientific and QGIS acceptance"
    project_crs = ET.SubElement(root, "projectCrs")

    def add_crs(parent):
        srs = ET.SubElement(parent, "spatialrefsys")
        ET.SubElement(srs, "authid").text = crs.to_string()
        ET.SubElement(srs, "wkt").text = crs.to_wkt()
        ET.SubElement(srs, "description").text = crs.to_string()
        ET.SubElement(srs, "geographicflag").text = "false"

    add_crs(project_crs)
    canvas = ET.SubElement(root, "mapcanvas")
    ET.SubElement(canvas, "projections").text = "1"
    dest = ET.SubElement(canvas, "destinationsrs")
    add_crs(dest)
    extent = ET.SubElement(canvas, "extent")
    for name, value in zip(("xmin", "ymin", "xmax", "ymax"), bounds, strict=True):
        ET.SubElement(extent, name).text = str(value)
    layers = ET.SubElement(root, "projectlayers")
    tree = ET.SubElement(
        root, "layer-tree-group", name="Pilot - not final inventory", checked="Qt::Checked"
    )
    specs = [
        ("training_points", "vector", "ogr", "training_points.geojson"),
        ("flood_mask", "raster", "gdal", "flood_mask.tif"),
    ]
    for name, kind, provider, filename in specs:
        ident = name + "_tg20_pilot"
        ET.SubElement(
            tree,
            "layer-tree-layer",
            id=ident,
            name=name,
            checked="Qt::Checked",
            source="./" + filename,
            providerKey=provider,
        )
        layer = ET.SubElement(
            layers, "maplayer", type=kind, autoRefreshEnabled="0", hasScaleBasedVisibilityFlag="0"
        )
        ET.SubElement(layer, "id").text = ident
        ET.SubElement(layer, "layername").text = name
        ET.SubElement(layer, "datasource").text = "./" + filename
        ET.SubElement(layer, "provider").text = provider
        if kind == "raster":
            pipe = ET.SubElement(layer, "pipe")
            renderer = ET.SubElement(
                pipe, "rasterrenderer", type="paletted", band="1", opacity="1", alphaBand="-1"
            )
            palette = ET.SubElement(renderer, "colorPalette")
            for value, color, label, alpha in [
                (0, "#d7dfd2", "Non-flood", 255),
                (1, "#126bce", "SAR flood candidate", 255),
                (255, "#ffffff", "NoData", 0),
            ]:
                ET.SubElement(
                    palette,
                    "paletteEntry",
                    value=str(value),
                    color=color,
                    label=label,
                    alpha=str(alpha),
                )
    with (folder / "pilot_review.qgs").open("xb") as stream:
        stream.write(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def review(folder: Path, old_sar_path: Path, old_optical_path: Path) -> dict:
    """Create new comparison artifacts inside a completed pilot; refuse existing outputs."""
    outputs = (
        "comparison.json",
        "training_points.geojson",
        "spatial_blocks.geojson",
        "pilot_review.qgs",
        "preview.png",
        "review_manifest.json",
    )
    for name in outputs:
        if (folder / name).exists():
            raise FileExistsError(folder / name)
    with rasterio.open(folder / "flood_mask.tif") as src:
        new = src.read(1)
        old_sar = read_on_grid(old_sar_path, src)
        old_optical = read_on_grid(old_optical_path, src)
        crs, affine = src.crs, src.transform
        area = abs(affine.a * affine.e)
    analysis = gpd.read_file(folder / "analysis_aoi.geojson").to_crs(crs)
    from rasterio.features import geometry_mask

    domain = geometry_mask(analysis.geometry, transform=affine, out_shape=new.shape, invert=True)
    result = {
        "comparison_grid": {
            "crs": crs.to_string(),
            "transform": list(affine)[:6],
            "shape": list(new.shape),
            "resampling": "nearest",
        },
        "new_sar_vs_old_sar": compare_masks(new, old_sar, domain, pixel_area_m2=area),
        "new_sar_vs_old_optical": compare_masks(new, old_optical, domain, pixel_area_m2=area),
        "old_sar_vs_old_optical_in_new_analysis": compare_masks(
            old_sar, old_optical, domain, pixel_area_m2=area
        ),
    }
    # Diagnose old area disagreement on the identical original grid, not the larger pilot grid.
    with rasterio.open(old_sar_path) as src:
        old = src.read(1)
        optical = read_on_grid(old_optical_path, src)
        old_area = abs(src.transform.a * src.transform.e)
        result["old_sar_vs_old_optical_full_original_extent"] = compare_masks(
            old, optical, pixel_area_m2=old_area
        )
        result["old_sar_flood_decomposition"] = {
            "total_pixels": int(np.sum(old == 1)),
            "optical_flood_pixels": int(np.sum((old == 1) & (optical == 1))),
            "optical_non_flood_pixels": int(np.sum((old == 1) & (optical == 0))),
            "optical_unknown_pixels": int(np.sum((old == 1) & (optical == 255))),
            "pixel_area_m2": old_area,
        }
    result["sources"] = {
        name: {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for name, path in (
            ("old_sar", old_sar_path),
            ("old_optical", old_optical_path),
            ("pilot", folder / "flood_mask.tif"),
        )
    }
    with (folder / "comparison.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
    with (folder / "training_points.csv").open(encoding="utf-8", newline="") as stream:
        points = list(csv.DictReader(stream))
    points_frame = gpd.GeoDataFrame(
        points,
        geometry=gpd.points_from_xy(
            [float(p["longitude"]) for p in points], [float(p["latitude"]) for p in points]
        ),
        crs=4326,
    )
    points_frame.to_file(folder / "training_points.geojson", driver="GeoJSON")
    rows = []
    block_size = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))["options"][
        "block_size_m"
    ]
    for block in sorted({p["block_id"] for p in points}):
        _city, bx, by = block.rsplit("_", 2)
        x, y = int(bx) * block_size, int(by) * block_size
        members = [p for p in points if p["block_id"] == block]
        rows.append(
            {
                "block_id": block,
                "flood_points": sum(int(p["label"]) == 1 for p in members),
                "non_flood_points": sum(int(p["label"]) == 0 for p in members),
                "geometry": box(x, y, x + block_size, y + block_size),
            }
        )
    if rows:
        gpd.GeoDataFrame(rows, crs=crs).to_crs(4326).to_file(
            folder / "spatial_blocks.geojson", driver="GeoJSON"
        )
    _qgis_project(folder, crs, analysis.total_bounds)
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch

    valid_rows, valid_cols = np.nonzero(domain)
    rs = slice(valid_rows.min(), valid_rows.max() + 1)
    cs = slice(valid_cols.min(), valid_cols.max() + 1)
    cmap = ListedColormap(["#d7dfd2", "#126bce"])
    fig, axes = plt.subplots(1, 3, figsize=(16, 6), constrained_layout=True)
    for ax, data, name in zip(
        axes,
        (old_sar, old_optical, new),
        (
            "Previous SAR | Mar -> Apr",
            "Previous optical | Mar -> Apr",
            "Pilot SAR | Aug-Oct -> Apr-May",
        ),
        strict=True,
    ):
        display = np.ma.masked_where(~domain | ~np.isin(data, [0, 1]), data)
        ax.imshow(display[rs, cs], cmap=cmap, vmin=0, vmax=1, interpolation="nearest")
        ax.set_title(name)
        ax.set_xticks([])
        ax.set_yticks([])
    axes[0].set_ylabel("North up | same analysis AOI and 30 m grid")
    fig.legend(
        handles=[
            Patch(facecolor="#126bce", label="Flood candidate"),
            Patch(facecolor="#d7dfd2", label="Classified non-flood"),
            Patch(facecolor="white", edgecolor="#888888", label="Unknown / no old coverage"),
        ],
        loc="lower center",
        ncol=3,
    )
    fig.suptitle("Atyrau real pilot | method comparison, NOT independent validation", fontsize=14)
    fig.savefig(folder / "preview.png", dpi=170)
    plt.close(fig)
    manifest = {
        "files": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.iterdir())
            if p.is_file()
        },
        "qgis_visual_acceptance": "pending; project generated, not opened in QGIS",
        "comparison_not_accuracy": True,
    }
    with (folder / "review_manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
    return result
