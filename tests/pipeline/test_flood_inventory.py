
import numpy as np

from src.pipeline.flood_inventory import (
    MIN_DISTANCE,
    SCALE,
    get_crs,
    select_spaced_pixels,
)


def test_city_crs():
    assert get_crs(
        (71.25, 51.05, 71.65, 51.31)
    ) == "EPSG:32642"

    assert get_crs(
        (51.70, 47.01, 52.09, 47.23)
    ) == "EPSG:32639"


def test_balanced_sampling():
    data = np.zeros((100, 100), dtype=np.uint8)

    data[:, 50:] = 1

    result = select_spaced_pixels(data)

    assert len(result[0]) == 200
    assert len(result[1]) == 200

    for label, points in result.items():
        for row, col in points:
            assert data[row, col] == label


def test_minimum_distance():
    data = np.zeros((100, 100), dtype=np.uint8)

    data[:, 50:] = 1

    result = select_spaced_pixels(data)

    points = np.array(result[0] + result[1]) * SCALE

    differences = (
        points[:, None, :] - points[None, :, :]
    )

    distances = np.linalg.norm(
        differences, axis=2
    )

    np.fill_diagonal(distances, np.inf)

    assert distances.min() >= MIN_DISTANCE


def test_nodata_excluded():
    data = np.full((100, 100), 255, dtype=np.uint8)

    data[10:40, 10:40] = 0
    data[60:90, 60:90] = 1

    result = select_spaced_pixels(data)

    assert len(result[0]) > 0

    for label, points in result.items():
        for row, col in points:
            assert data[row, col] == label


def test_reproducibility():
    data = np.zeros((100, 100), dtype=np.uint8)

    data[:, 50:] = 1

    first = select_spaced_pixels(data)
    second = select_spaced_pixels(data)

    assert first == second


def test_missing_flood_class():
    data = np.zeros((100, 100), dtype=np.uint8)

    result = select_spaced_pixels(data)

    assert result == {0: [], 1: []}
