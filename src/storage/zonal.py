"""Five-class pixel-centre summaries clipped to the raster footprint."""

import numpy as np
import rasterio
from rasterio.features import geometry_mask


def summarize_classes(directory, zones):
    counts = np.zeros((len(zones), 5), dtype=np.int64)
    domain = np.zeros(len(zones), dtype=np.int64)
    with rasterio.open(directory / "classes.tif") as source:
        for _, window in source.block_windows(1):
            values = source.read(1, window=window)
            for index, zone in enumerate(zones):
                selected = geometry_mask(
                    [zone["geometry"]],
                    out_shape=values.shape,
                    transform=source.window_transform(window),
                    invert=True,
                    all_touched=False,
                )
                domain[index] += int(selected.sum())
                counts[index] += np.bincount(values[selected], minlength=6)[1:6]
    return [
        {"domain_cells": int(size), "valid_cells": int(count.sum()), "class_counts": count.tolist()}
        for size, count in zip(domain, counts, strict=True)
    ]


def store_classes(connection, run_pk, city_id, data_kind, directory, zones, boundaries):
    summaries = summarize_classes(directory, zones)
    for summary, boundary in zip(summaries, boundaries, strict=True):
        boundary_id = boundary["boundary_id"]
        connection.execute(
            """INSERT INTO flood.boundary_coverage
            (run_pk,boundary_id,city_id,data_kind,domain_cells,valid_cells)
            VALUES (%s,%s,%s,%s,%s,%s)""",
            (
                run_pk,
                boundary_id,
                city_id,
                data_kind,
                summary["domain_cells"],
                summary["valid_cells"],
            ),
        )
        for index, count in enumerate(summary["class_counts"], 1):
            connection.execute(
                """INSERT INTO flood.boundary_classes (run_pk,boundary_id,class_id,pixel_count)
                VALUES (%s,%s,%s,%s)""",
                (run_pk, boundary_id, index, count),
            )
