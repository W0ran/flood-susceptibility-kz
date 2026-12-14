import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import numpy as np
import pytest
from PIL import Image
from src.api.errors import APIError
from src.api.tiles.cache import TileCache
from src.api.tiles.schemas import LegendEntry
from src.api.tiles.service import TileContext, TileService


@pytest.fixture
def palette_context() -> TileContext:
    colours = ["#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026"]
    bounds = [0, 0.2, 0.4, 0.6, 0.8, 1]
    return TileContext(
        {"data_kind": "synthetic_test"},
        {},
        {},
        [
            LegendEntry(
                class_id=i + 1,
                name=f"synthetic-{i + 1}",
                lower_bound=bounds[i],
                upper_bound=bounds[i + 1],
                lower_inclusive=i == 0,
                upper_inclusive=True,
                colour=colour,
            )
            for i, colour in enumerate(colours)
        ],
    )


def test_signed_class_breaks_and_transparency(palette_context: TileContext) -> None:
    values = np.array(
        [[0, 0.2, 0.20001, 0.4, 0.40001, 0.6, 0.60001, 0.8, 0.80001, 1, -9999, np.nan]]
    )
    valid = np.ones(values.shape, dtype=bool)
    png = TileService.colourize(values, valid, palette_context, "rf_score")
    pixels = np.array(Image.open(BytesIO(png)))
    colours = np.array(
        [[int(c.colour[i : i + 2], 16) for i in (1, 3, 5)] + [255] for c in palette_context.legend]
    )
    assert np.array_equal(pixels[0, :10], colours[[0, 0, 1, 1, 2, 2, 3, 3, 4, 4]])
    assert np.all(pixels[0, 10:] == 0)


@pytest.mark.parametrize("size", [128, 256, 512])
def test_category_png_has_exact_palette(palette_context: TileContext, size: int) -> None:
    values = np.resize(np.array([0, 1, 2, 3, 4, 5, 255], dtype="uint8"), (size, size))
    png = TileService.colourize(
        values, np.ones(values.shape, dtype=bool), palette_context, "classes"
    )
    image = Image.open(BytesIO(png))
    assert image.mode == "RGBA" and image.size == (size, size)
    expected = {(0, 0, 0, 0)} | {
        tuple([int(c.colour[i : i + 2], 16) for i in (1, 3, 5)] + [255])
        for c in palette_context.legend
    }
    assert set(map(tuple, np.array(image).reshape(-1, 4))) == expected


def test_valid_mask_is_transparent(palette_context: TileContext) -> None:
    png = TileService.colourize(
        np.ones((4, 4)), np.zeros((4, 4), dtype=bool), palette_context, "classes"
    )
    assert np.all(np.array(Image.open(BytesIO(png))) == 0)


def test_bounded_lru_and_identity() -> None:
    cache = TileCache(1000, 1)
    first, _ = cache.get_or_create("first", lambda: b"PNG")
    again, status = cache.get_or_create("first", lambda: b"wrong")
    second, _ = cache.get_or_create("second", lambda: b"PNG")
    assert again == first and status == "HIT"
    assert first.etag != second.etag
    assert cache.snapshot()["entries"] == 1 and cache.snapshot()["evictions"] == 1
    assert cache.snapshot()["bytes"] <= 1000
    _, status = cache.get_or_create("first", lambda: b"PNG")
    assert status == "MISS"


def test_single_flight_concurrent_access() -> None:
    cache = TileCache(10000, 10)
    calls = []

    def render() -> bytes:
        calls.append(1)
        time.sleep(0.05)
        return b"synthetic-png"

    with ThreadPoolExecutor(max_workers=20) as executor:
        results = list(executor.map(lambda _: cache.get_or_create("same", render), range(40)))
    assert len(calls) == 1
    assert {tile.png for tile, _ in results} == {b"synthetic-png"}
    assert cache.snapshot()["pending"] == 0
    assert cache.snapshot()["coalesced"] > 0


@pytest.mark.parametrize("bytes_limit,entry_limit", [(0, 10), (100, 10), (1000, 0)])
def test_cache_bypass_budget(bytes_limit: int, entry_limit: int) -> None:
    cache = TileCache(bytes_limit, entry_limit)
    cache.get_or_create("tile", lambda: b"image")
    assert cache.snapshot()["entries"] == cache.snapshot()["bytes"] == 0


def test_failures_are_not_cached() -> None:
    cache = TileCache(1000, 10)

    def fail() -> bytes:
        raise APIError(503, "asset_unavailable", "Unavailable")

    with pytest.raises(APIError):
        cache.get_or_create("tile", fail)
    assert cache.snapshot()["pending"] == 0
    assert cache.get_or_create("tile", lambda: b"fixed")[0].png == b"fixed"


def test_inflight_is_bounded() -> None:
    cache = TileCache(1000, 10, max_pending=1)
    started, release = threading.Event(), threading.Event()

    def render() -> bytes:
        started.set()
        assert release.wait(2)
        return b"done"

    with ThreadPoolExecutor(max_workers=1) as executor:
        job = executor.submit(cache.get_or_create, "one", render)
        assert started.wait(2)
        try:
            with pytest.raises(APIError) as error:
                cache.get_or_create("two", lambda: b"two")
            assert error.value.code == "tile_busy"
        finally:
            release.set()
        assert job.result()[0].png == b"done"
