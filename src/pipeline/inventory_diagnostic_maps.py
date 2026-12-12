"""Human-readable PNG maps for the Atyrau diagnostic experiment, without QGIS."""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import FuncFormatter

from pipeline.inventory_diagnostic_analysis import read
from pipeline.inventory_diagnostics import bit_layers, save_json


def adorn(ax, bounds, *, scale_km=5):
    left, bottom, right, top = bounds
    ax.set_xlim(left, right)
    ax.set_ylim(bottom, top)
    ax.set_aspect("equal")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x / 1000:.1f}"))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y / 1000:.1f}"))
    ax.set_xlabel("UTM easting (km), EPSG:32639")
    ax.set_ylabel("UTM northing (km)")
    x = left + 0.06 * (right - left)
    y = bottom + 0.06 * (top - bottom)
    ax.plot([x, x + scale_km * 1000], [y, y], color="black", lw=3)
    ax.text(
        x + scale_km * 500,
        y + 0.015 * (top - bottom),
        f"{scale_km:g} km",
        ha="center",
        fontsize=9,
        bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none", "pad": 1},
    )
    ax.annotate(
        "N",
        xy=(0.95, 0.96),
        xytext=(0.95, 0.84),
        xycoords="axes fraction",
        ha="center",
        fontsize=12,
        fontweight="bold",
        arrowprops={"arrowstyle": "-|>", "color": "black"},
    )


def draw_codes(ax, data, extent, colors, *, bounds):
    masked = np.ma.masked_where(data < 0, data)
    ax.imshow(
        masked,
        cmap=ListedColormap(colors),
        norm=BoundaryNorm(np.arange(-0.5, len(colors) + 0.5), len(colors)),
        extent=extent,
        interpolation="nearest",
    )
    adorn(ax, bounds, scale_km=5 if bounds[2] - bounds[0] > 15000 else 1)


def render(
    folder, pilot, *, figures_subdir="figures", sites_file="control_sites.json", controls_only=False
):
    folder = Path(folder)
    pilot = Path(pilot)
    figures = folder / figures_subdir
    figures.mkdir(exist_ok=False)
    sar = read(pilot / "flood_mask.tif")[0]
    optical = read(folder / "optical_masks.tif")[0]
    cover, season, occ = read(folder / "context.tif")
    inside = season != 255
    perm12 = inside & (season == 12)
    perm90 = inside & ((season == 12) | (occ >= 90))
    with rasterio.open(pilot / "flood_mask.tif") as src:
        affine = src.transform
        crs = src.crs
        extent = [src.bounds.left, src.bounds.right, src.bounds.bottom, src.bounds.top]
    aoi = gpd.read_file(pilot / "analysis_aoi.geojson").to_crs(crs)
    rivers = gpd.read_file(folder / "rivers.geojson").to_crs(crs)
    bounds = tuple(aoi.total_bounds)

    def overlays(ax):
        aoi.boundary.plot(ax=ax, color="#202020", linewidth=1)
        if len(rivers):
            rivers.plot(ax=ax, color="#00a6d6", linewidth=1.0, alpha=0.9)

    def finish(fig, name):
        if controls_only and not name.startswith("control_"):
            plt.close(fig)
            return
        # Control figures already carry an outside legend and the scientific
        # limitation in their title. A second footer would overlap that legend.
        if not fig.legends:
            fig.text(
                0.5,
                -0.035,
                "Diagnostic candidates, not verified flood labels. "
                "Rivers: approximate HydroSHEDS context. Permanent water: historical JRC.",
                ha="center",
                fontsize=9,
            )
        fig.savefig(figures / name, dpi=170, bbox_inches="tight")
        plt.close(fig)

    common = inside & np.isin(sar, [0, 1]) & np.isin(optical, [0, 1])
    agreement = np.full(sar.shape, -1, dtype=np.int8)
    agreement[inside] = 4
    agreement[common & (sar == 0) & (optical == 0)] = 0
    agreement[common & (sar == 1) & (optical == 1)] = 1
    agreement[common & (sar == 1) & (optical == 0)] = 2
    agreement[common & (sar == 0) & (optical == 1)] = 3
    agreement[perm12] = 5
    agreecolors = ["#e6e7e4", "#813d9c", "#e98328", "#13a39a", "#b8b8b8", "#1555af"]
    agreelabels = [
        "Both classified non-flood",
        "Both candidates",
        "SAR only (optical non-flood)",
        "Optical only (SAR non-flood)",
        "Not jointly classified",
        "Permanent water (JRC seasonality=12)",
    ]
    shared = [
        Line2D([0], [0], color="#202020", label="Analysis AOI"),
        Line2D([0], [0], color="#00a6d6", label="Approximate river centerline"),
    ]
    for name, mask, permanent, color, title in [
        (
            "01_sar_candidates.png",
            sar,
            perm12,
            "#e98328",
            "SAR candidates: OR over 11 observations",
        ),
        (
            "02_optical_candidates.png",
            optical,
            perm90,
            "#13a39a",
            "Sentinel-2 candidates: repeated water + dry reference",
        ),
    ]:
        data = np.full(mask.shape, -1, dtype=np.int8)
        data[inside] = 2
        data[inside & (mask == 0)] = 0
        data[inside & (mask == 1)] = 1
        data[permanent] = 3
        fig, ax = plt.subplots(figsize=(11, 10), layout="constrained")
        draw_codes(ax, data, extent, ["#e6e7e4", color, "#b8b8b8", "#1555af"], bounds=bounds)
        overlays(ax)
        ax.set_title(
            title + "\nReference Aug 1-Oct 15, 2023 | Event Apr 10-May 20, 2024 (ends exclusive)",
            fontsize=13,
        )
        ax.legend(
            handles=[
                Patch(facecolor="#e6e7e4", label="Class 0: classified non-flood"),
                Patch(facecolor=color, label="Class 1: candidate flood"),
                Patch(facecolor="#b8b8b8", label="NoData / unclassified"),
                Patch(facecolor="#1555af", label="Excluded historical permanent water"),
                *shared,
            ],
            loc="lower right",
            fontsize=8,
        )
        finish(fig, name)
    fig, ax = plt.subplots(figsize=(11, 10), layout="constrained")
    draw_codes(ax, agreement, extent, agreecolors, bounds=bounds)
    overlays(ax)
    ax.set_title(
        "SAR / Sentinel-2 agreement on common valid pixels\n"
        "Same AOI, grid and reference/event windows; NOT independent accuracy",
        fontsize=13,
    )
    ax.legend(
        handles=[
            *[
                Patch(facecolor=c, label=label)
                for c, label in zip(agreecolors, agreelabels, strict=True)
            ],
            *shared,
        ],
        loc="lower right",
        fontsize=8,
    )
    finish(fig, "03_agreement.png")
    flags = read(folder / "sar_bits.tif")[0]
    scenes = json.loads((folder / "sar_scenes.json").read_text())["scenes"]
    frequency = bit_layers(flags, len(scenes)).sum(axis=0)
    frequency = np.ma.masked_where(~inside | perm12, frequency)
    fig, ax = plt.subplots(figsize=(11, 10), layout="constrained")
    image = ax.imshow(
        frequency, extent=extent, cmap="magma_r", vmin=0, vmax=11, interpolation="nearest"
    )
    overlays(ax)
    adorn(ax, bounds)
    ax.set_title(
        "SAR number of detections across 11 observations\n"
        "A single detection is sufficient in the unchanged inventory algorithm"
    )
    fig.colorbar(image, ax=ax, shrink=0.65, label="Number of detections (0-11)")
    finish(fig, "04_sar_recurrence.png")
    event_counts = read(folder / "optical_counts_event.tif")
    fig, axes = plt.subplots(1, 2, figsize=(17, 8), layout="constrained")
    for ax, values, title in zip(
        axes,
        event_counts[:2],
        ["Clear classified observation days", "Optical water observation days"],
        strict=True,
    ):
        image = ax.imshow(
            np.ma.masked_where(~inside, values),
            extent=extent,
            cmap="viridis",
            vmin=0,
            interpolation="nearest",
        )
        overlays(ax)
        adorn(ax, bounds)
        ax.set_title(title)
        fig.colorbar(image, ax=ax, shrink=0.65, label="Days")
    finish(fig, "05_optical_observations.png")
    rgb_ref = np.moveaxis(read(folder / "rgb_reference.tif"), 0, -1)
    rgb_event = np.moveaxis(read(folder / "rgb_event.tif"), 0, -1)
    # Transparent outside AOI: black padding must not look like dark water.
    rgb_ref = np.dstack((rgb_ref, inside.astype(np.uint8) * 255))
    rgb_event = np.dstack((rgb_event, inside.astype(np.uint8) * 255))
    sites = json.loads((folder / sites_file).read_text())
    fig, ax = plt.subplots(figsize=(11, 10), layout="constrained")
    ax.imshow(rgb_event, extent=extent, interpolation="nearest")
    overlays(ax)
    adorn(ax, bounds)
    for i, site in enumerate(sites):
        if site["status"] != "selected":
            continue
        x, y = affine * (site["col"] + 0.5, site["row"] + 0.5)
        ax.add_patch(
            Rectangle(
                (x - 2000, y - 2000), 4000, 4000, fill=False, edgecolor="#ffdd00", linewidth=1.5
            )
        )
        ax.text(
            x,
            y,
            str(i + 1),
            fontsize=13,
            fontweight="bold",
            color="black",
            bbox={"facecolor": "#ffdd00", "alpha": 0.85, "edgecolor": "none"},
        )
    ax.set_title(
        "Control-site overview: clear-pixel Sentinel-2 event median\n"
        "Yellow squares: 4 x 4 km; same display stretch for before/after composites"
    )
    finish(fig, "06_control_overview.png")
    for i, site in enumerate(sites):
        if site["status"] != "selected":
            continue
        x, y = affine * (site["col"] + 0.5, site["row"] + 0.5)
        sitebounds = (x - 2000, y - 2000, x + 2000, y + 2000)
        fig, axes = plt.subplots(2, 2, figsize=(13, 12), layout="constrained")
        for ax, rgb, title in zip(
            axes[0],
            (rgb_ref, rgb_event),
            (
                "Reference clear-pixel median: Aug-Oct 2023",
                "Event clear-pixel median: Apr-May 2024",
            ),
            strict=True,
        ):
            ax.imshow(rgb, extent=extent, interpolation="nearest")
            adorn(ax, sitebounds, scale_km=1)
            overlays(ax)
            ax.set_xlim(sitebounds[0], sitebounds[2])
            ax.set_ylim(sitebounds[1], sitebounds[3])
            ax.set_title(title, fontsize=11)
        draw_codes(axes[1, 0], agreement, extent, agreecolors, bounds=sitebounds)
        overlays(axes[1, 0])
        axes[1, 0].set_xlim(sitebounds[0], sitebounds[2])
        axes[1, 0].set_ylim(sitebounds[1], sitebounds[3])
        axes[1, 0].set_title("Candidate agreement / disagreement")
        image = axes[1, 1].imshow(
            np.ma.masked_where(~inside, event_counts[1]),
            extent=extent,
            cmap="Blues",
            vmin=0,
            vmax=max(2, int(event_counts[1][inside].max())),
            interpolation="nearest",
        )
        adorn(axes[1, 1], sitebounds, scale_km=1)
        overlays(axes[1, 1])
        axes[1, 1].set_xlim(sitebounds[0], sitebounds[2])
        axes[1, 1].set_ylim(sitebounds[1], sitebounds[3])
        axes[1, 1].set_title("Optical water days, unchanged MNDWI/NDVI tests")
        fig.colorbar(image, ax=axes[1, 1], shrink=0.7, label="Water days")
        fig.legend(
            handles=[
                Patch(facecolor=c, label=label)
                for c, label in zip(agreecolors, agreelabels, strict=True)
            ],
            loc="outside lower center",
            ncol=2,
            fontsize=8,
        )
        fig.suptitle(
            f"Control {i + 1}: {site['id']} | automatic diagnostic selection, not ground truth",
            fontsize=13,
        )
        finish(fig, f"control_{i + 1}_{site['id']}.png")
    save_json(
        folder / (figures_subdir + "_manifest.json"),
        {
            "figures": [p.name for p in sorted(figures.glob("*.png"))],
            "qgis_review_performed": False,
            "map_scale": "projected UTM metres; explicit scale bars",
            "controls": "automatically selected strata; not representative accuracy sample",
            "rgb": "median clear composites, not simultaneous before/after acquisitions",
        },
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("--figures-subdir", default="figures")
    parser.add_argument("--sites-file", default="control_sites.json")
    parser.add_argument("--controls-only", action="store_true")
    args = parser.parse_args()
    render(
        args.folder,
        args.pilot,
        figures_subdir=args.figures_subdir,
        sites_file=args.sites_file,
        controls_only=args.controls_only,
    )
