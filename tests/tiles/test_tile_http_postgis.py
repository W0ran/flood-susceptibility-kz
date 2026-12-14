import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from typing import Any

import morecantile
import numpy as np
import pytest
import rasterio
from PIL import Image
from psycopg import Connection
from pyproj import Transformer
from src.api.tiles.cache import TileCache

tms = morecantile.tms.get("WebMercatorQuad")
pytestmark = pytest.mark.postgis


def tile_url(
    run: dict,
    layer: str = "classes",
    zoom: int = 12,
    size: int = 256,
    point: tuple[float, float] | None = None,
) -> str:
    bbox = run["bbox"]
    lon, lat = point or ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
    tile = tms.tile(lon, lat, zoom)
    return (
        f"/tiles/petropavl/{tile.z}/{tile.x}/{tile.y}.png?run_id={run['run_id']}"
        f"&layer={layer}&tile_size={size}&data_kind=synthetic_test"
    )


@contextmanager
def changed_asset(owner: Connection, run_pk: int, column: str, value: Any):
    from psycopg import sql
    from psycopg.types.json import Jsonb

    original = owner.execute(
        "SELECT * FROM flood.assets WHERE run_pk=%s AND bundle='maps' AND filename='classes.tif'",
        (run_pk,),
    ).fetchone()
    update = sql.SQL(
        "UPDATE flood.assets SET {}=%s WHERE run_pk=%s AND bundle='maps' AND filename='classes.tif'"
    ).format(sql.Identifier(column))
    owner.execute(update, (Jsonb(value) if isinstance(value, dict) else value, run_pk))
    owner.commit()
    try:
        yield
    finally:
        owner.execute(
            update,
            (
                Jsonb(original[column]) if isinstance(original[column], dict) else original[column],
                run_pk,
            ),
        )
        owner.commit()


@pytest.mark.parametrize("scene", ["synthetic-large-utm42", "synthetic-rotated-utm39"])
@pytest.mark.parametrize("layer", ["classes", "rf_score"])
def test_large_crs_png(tile_http: tuple, tile_data: dict, scene: str, layer: str) -> None:
    run = tile_data["runs"][scene]
    response = tile_http[0].get(tile_url(run, layer))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/png"
    image = Image.open(BytesIO(response.content))
    assert image.size == (256, 256) and image.mode == "RGBA"
    pixels = np.array(image)
    assert np.any(pixels[:, :, 3] == 255)
    legend = (
        tile_http[0]
        .get(f"/api/v1/tiles/petropavl/legend?run_id={run['run_id']}&data_kind=synthetic_test")
        .json()
    )
    allowed = {(0, 0, 0, 0)} | {
        tuple([int(c["colour"][i : i + 2], 16) for i in (1, 3, 5)] + [255])
        for c in legend["classes"]
    }
    assert set(map(tuple, pixels.reshape(-1, 4))) <= allowed
    with rasterio.open(tile_data["root"] / scene / (layer + ".tif")) as source:
        assert source.overviews(1) == [2, 4, 8]
        assert source.shape[0] >= 2048 and source.shape[1] >= 2048


def test_tilejson_layers_and_version_binding(tile_http: tuple, tile_data: dict) -> None:
    client, _ = tile_http
    run = tile_data["runs"]["synthetic-large-utm42"]
    selection = f"run_id={run['run_id']}&data_kind=synthetic_test"
    layers = client.get("/api/v1/tiles/petropavl/layers?" + selection)
    assert layers.status_code == 200, layers.text
    body = layers.json()
    assert {layer["id"] for layer in body["layers"]} == {"classes", "rf_score"}
    for layer in body["layers"]:
        response = client.get(layer["tilejson"])
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["tilejson"] == "3.0.0" and data["scheme"] == "xyz"
        assert data["crs"] == "EPSG:3857" and data["contract_version"] == "tg26-v1"
        assert data["result_version"] == body["version"]
        assert data["tiles"][0].startswith("/tiles/petropavl/{z}/{x}/{y}.png?")
        assert data["unit"] == layer["unit"] and data["resampling"] == layer["resampling"]
        assert client.get(data["legend"]).json()["version"] == body["version"]
    summary = client.get("/api/v1/summary?city=petropavl&" + selection).json()
    assert summary["version"] == body["version"]
    cities = client.get("/api/v1/cities?data_kind=synthetic_test").json()
    assert body["version"] in next(c for c in cities if c["id"] == "petropavl")["results"]
    assert "file:" not in layers.text and "run_pk" not in layers.text
    assert "uri" not in json.dumps(body) and str(tile_data["root"]) not in layers.text


@pytest.mark.parametrize("scene", ["synthetic-large-utm42", "synthetic-rotated-utm39"])
def test_nodata_and_outside_are_transparent(tile_http: tuple, tile_data: dict, scene: str) -> None:
    run = tile_data["runs"][scene]
    grid = run["grid_definition"]
    from affine import Affine

    x, y = Affine(*grid["transform"]) @ (grid["shape"][1] * 0.4, grid["shape"][0] * 0.4)
    point = Transformer.from_crs(grid["crs"], 4326, always_xy=True).transform(x, y)
    for layer in ("classes", "rf_score"):
        response = tile_http[0].get(tile_url(run, layer, zoom=16, point=point))
        assert response.status_code == 200, response.text
        assert np.all(np.array(Image.open(BytesIO(response.content)))[:, :, 3] == 0)
    outside = tile_http[0].get(tile_url(run, point=(0, 0)))
    assert outside.status_code == 200
    assert np.all(np.array(Image.open(BytesIO(outside.content))) == 0)


@pytest.mark.parametrize("size", [256, 512])
def test_categorical_pixel_matches_explain(tile_http: tuple, tile_data: dict, size: int) -> None:
    client, _ = tile_http
    run = tile_data["runs"]["synthetic-tg22"]
    lon, lat = tile_data["point"]
    response = client.get(tile_url(run, zoom=18, size=size, point=(lon, lat)))
    assert response.status_code == 200, response.text
    explanation = client.get(
        f"/api/v1/explain?city=petropavl&run_id={run['run_id']}"
        f"&lon={lon}&lat={lat}&data_kind=synthetic_test"
    ).json()
    legend = client.get(
        "/api/v1/tiles/petropavl/legend?run_id=" + run["run_id"] + "&data_kind=synthetic_test"
    ).json()
    tile = tms.tile(lon, lat, 18)
    bounds = tms.xy_bounds(tile)
    mx, my = Transformer.from_crs(4326, 3857, always_xy=True).transform(lon, lat)
    column = int((mx - bounds.left) / (bounds.right - bounds.left) * size)
    row = int((bounds.top - my) / (bounds.top - bounds.bottom) * size)
    colour = legend["classes"][explanation["class_id"] - 1]["colour"]
    expected = [int(colour[i : i + 2], 16) for i in (1, 3, 5)] + [255]
    assert list(np.array(Image.open(BytesIO(response.content)))[row, column]) == expected
    assert legend["version"] == explanation["version"]


def test_http_cache_and_conditional_requests(tile_http: tuple, tile_data: dict) -> None:
    client, app = tile_http
    app.state.tile_service.cache = TileCache(1_000_000, 8)
    url = tile_url(tile_data["runs"]["synthetic-large-utm42"])
    first, second = client.get(url), client.get(url)
    assert first.status_code == second.status_code == 200
    assert first.headers["x-tile-cache"] == "MISS" and second.headers["x-tile-cache"] == "HIT"
    assert first.content == second.content and first.headers["etag"] == second.headers["etag"]
    conditional = client.get(
        url,
        headers={
            "If-None-Match": "W/" + first.headers["etag"],
            "Origin": "https://frontend.example",
        },
    )
    assert conditional.status_code == 304 and conditional.content == b""
    assert conditional.headers["access-control-allow-origin"] == "https://frontend.example"
    assert "must-revalidate" in conditional.headers["cache-control"]
    assert client.get(url.replace("data_kind=synthetic_test", "data_kind=real")).status_code == 404
    assert client.get("/api/v1/tiles/petropavl/layers").status_code == 404


@pytest.mark.parametrize(
    "uri",
    [
        "https://169.254.169.254/latest/meta-data/",
        "http://localhost/secret.tif",
        "s3://bucket/private.tif",
        "file://server/share/image.tif",
        "file:relative.tif",
        "file:///../../private.tif",
        "/vsicurl/http://localhost/a.tif",
        "file:///missing.tif",
    ],
)
def test_unsafe_assets_never_hit_cache(
    tile_http: tuple, tile_data: dict, tile_owner: Connection, uri: str
) -> None:
    run = tile_data["runs"]["synthetic-large-utm42"]
    url = tile_url(run)
    first = tile_http[0].get(url)
    assert first.status_code == 200
    with changed_asset(tile_owner, run["run_pk"], "uri", uri):
        response = tile_http[0].get(url, headers={"If-None-Match": first.headers["etag"]})
        assert response.status_code == 503, response.text
        assert uri not in response.text and "file:" not in response.text


def test_corrupt_hash_and_vrt_rejected(
    tile_http: tuple, tile_data: dict, tile_owner: Connection
) -> None:
    run = tile_data["runs"]["synthetic-large-utm42"]
    with changed_asset(tile_owner, run["run_pk"], "sha256", "0" * 64):
        assert tile_http[0].get(tile_url(run)).status_code == 503
    path = tile_data["root"] / "synthetic-disguised.tif"
    payload = b'<VRTDataset rasterXSize="4" rasterYSize="4"></VRTDataset>'
    path.write_bytes(payload)
    with (
        changed_asset(tile_owner, run["run_pk"], "uri", path.as_uri()),
        changed_asset(tile_owner, run["run_pk"], "sha256", hashlib.sha256(payload).hexdigest()),
        changed_asset(tile_owner, run["run_pk"], "size_bytes", len(payload)),
    ):
        for url in (
            tile_url(run),
            "/api/v1/tiles/petropavl/tilejson.json?"
            f"run_id={run['run_id']}&data_kind=synthetic_test",
        ):
            response = tile_http[0].get(url)
            assert response.status_code == 503, response.text
    path.unlink()


def test_configured_sizes_and_zoom_limits(tile_http: tuple, tile_data: dict) -> None:
    client, app = tile_http
    settings = app.state.settings
    original = settings.xyz_max_zoom
    settings.xyz_max_zoom = 10
    try:
        assert (
            client.get(tile_url(tile_data["runs"]["synthetic-large-utm42"], zoom=11)).status_code
            == 422
        )
        assert (
            client.get(tile_url(tile_data["runs"]["synthetic-large-utm42"], size=128)).status_code
            == 422
        )
    finally:
        settings.xyz_max_zoom = original


@pytest.mark.parametrize("scene", ["synthetic-large-utm42", "synthetic-rotated-utm39"])
def test_large_native_cell_alignment(tile_http: tuple, tile_data: dict, scene: str) -> None:
    path = tile_data["root"] / scene / "classes.tif"
    with rasterio.open(path) as source:
        row, column = source.height // 2 + 40, source.width // 2 + 40
        code = int(source.read(1, window=rasterio.windows.Window(column, row, 1, 1))[0, 0])
        sx, sy = source.transform @ (column + 0.5, row + 0.5)
        lon, lat = Transformer.from_crs(source.crs, 4326, always_xy=True).transform(sx, sy)
    run = tile_data["runs"][scene]
    response = tile_http[0].get(tile_url(run, zoom=16, point=(lon, lat)))
    assert response.status_code == 200, response.text
    bbox = tms.xy_bounds(tms.tile(lon, lat, 16))
    mx, my = Transformer.from_crs(4326, 3857, always_xy=True).transform(lon, lat)
    px = int((mx - bbox.left) / (bbox.right - bbox.left) * 256)
    py = int((bbox.top - my) / (bbox.top - bbox.bottom) * 256)
    legend = (
        tile_http[0]
        .get("/api/v1/tiles/petropavl/legend?run_id=" + run["run_id"] + "&data_kind=synthetic_test")
        .json()["classes"]
    )
    expected = [int(legend[code - 1]["colour"][i : i + 2], 16) for i in (1, 3, 5)] + [255]
    assert list(np.array(Image.open(BytesIO(response.content)))[py, px]) == expected


def test_concurrent_http_tiles(tile_http: tuple, tile_data: dict) -> None:
    client, app = tile_http
    app.state.tile_service.cache = TileCache(20_000_000, 20)
    run = tile_data["runs"]["synthetic-large-utm42"]
    urls = [tile_url(run, layer) for layer in ("classes", "rf_score")]
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda index: client.get(urls[index % 2]), range(40)))
    assert all(response.status_code == 200 for response in results)
    assert len({response.content for response in results[::2]}) == 1
    assert len({response.content for response in results[1::2]}) == 1
    snapshot = app.state.tile_service.cache.snapshot()
    assert snapshot["pending"] == 0 and snapshot["entries"] == 2
    assert snapshot["bytes"] <= 20_000_000


def test_version_separated_cache(tile_http: tuple, tile_context_factory: Any) -> None:
    context, query = tile_context_factory("synthetic-large-utm42")
    second = replace(context, run={**context.run, "run_id": "synthetic-cache-version-2"})
    service = tile_http[1].state.tile_service
    service.cache = TileCache(2_000_000, 10)
    bbox = context.run["bbox"]
    coordinate = tms.tile((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2, 12)
    one, _ = service.tile(context, query, coordinate.x, coordinate.y, coordinate.z)
    two, status = service.tile(second, query, coordinate.x, coordinate.y, coordinate.z)
    assert one.png == two.png and one.etag != two.etag and status == "MISS"


def test_registered_replacement_invalidates_png(
    tile_http: tuple, tile_data: dict, tile_owner: Connection, tmp_path: Any
) -> None:
    from rasterio.shutil import copy as copy_cog

    run = tile_data["runs"]["synthetic-large-utm42"]
    url = tile_url(run)
    first = tile_http[0].get(url)
    assert first.status_code == 200
    raw, replacement = tmp_path / "raw.tif", tile_data["root"] / "synthetic-replacement.tif"
    with rasterio.open(tile_data["root"] / run["run_id"] / "classes.tif") as source:
        with rasterio.open(raw, "w", **source.profile) as target:
            for _, window in source.block_windows(1):
                data = source.read(1, window=window)
                target.write(np.where(data > 0, data % 5 + 1, 0).astype("uint8"), 1, window=window)
    copy_cog(raw, replacement, driver="COG", BLOCKSIZE=256, RESAMPLING="NEAREST")
    checksum = hashlib.sha256(replacement.read_bytes()).hexdigest()
    try:
        with (
            changed_asset(tile_owner, run["run_pk"], "uri", replacement.as_uri()),
            changed_asset(tile_owner, run["run_pk"], "sha256", checksum),
            changed_asset(tile_owner, run["run_pk"], "size_bytes", replacement.stat().st_size),
        ):
            second = tile_http[0].get(url, headers={"If-None-Match": first.headers["etag"]})
            assert second.status_code == 200, second.text
            assert (
                second.content != first.content and second.headers["etag"] != first.headers["etag"]
            )
            assert second.headers["x-tile-cache"] == "MISS"
    finally:
        tile_http[1].state.tile_service.close()
        replacement.unlink()


def test_reader_pool_releases_handles(tile_context_factory: Any, tile_data: dict) -> None:
    from src.api.rasters import RasterStore
    from src.api.tiles.service import TileService

    context, query = tile_context_factory("synthetic-large-utm42")
    settings = tile_data["settings"].model_copy(update={"xyz_render_workers": 1})
    service = TileService(settings, RasterStore(settings), worker_mode=True)
    bbox = context.run["bbox"]
    coordinate = tms.tile((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2, 12)
    assert service.tile(context, query, coordinate.x, coordinate.y, coordinate.z)[0].png.startswith(
        b"\x89PNG\r\n\x1a\n"
    )
    slots = [service.readers.get_nowait() for _ in range(service.settings.xyz_render_workers)]
    datasets = [
        reader.dataset
        for slot in slots
        for reader in (slot.source, slot.mask)
        if reader is not None
    ]
    assert 0 < len(datasets) <= service.settings.xyz_render_workers * 2
    for slot in slots:
        service.readers.put(slot)
    service.close()
    assert all(dataset.closed for dataset in datasets)
    assert service.readers.qsize() == service.settings.xyz_render_workers


def test_render_process_lifecycle(tile_data: dict) -> None:
    from src.api.rasters import RasterStore
    from src.api.tiles.service import TileService

    settings = tile_data["settings"].model_copy(update={"xyz_render_workers": 1})
    service = TileService(settings, RasterStore(settings))
    try:
        service.start()
        processes = list(service.executor._processes.values())
        assert len(processes) == 1 and all(process.is_alive() for process in processes)
        service.ready()
    finally:
        service.close()
    assert all(not process.is_alive() for process in processes)


def test_unregistered_layers_are_not_advertised(
    tile_http: tuple, tile_data: dict, tile_owner: Connection
) -> None:
    from psycopg.types.json import Jsonb

    run = tile_data["runs"]["synthetic-large-utm42"]
    saved = tile_owner.execute(
        """DELETE FROM flood.assets
        WHERE run_pk=%s AND bundle='maps' AND filename='rf_score.tif' RETURNING *""",
        (run["run_pk"],),
    ).fetchone()
    tile_owner.commit()
    try:
        response = tile_http[0].get(
            "/api/v1/tiles/petropavl/layers?run_id=" + run["run_id"] + "&data_kind=synthetic_test"
        )
        assert response.status_code == 200, response.text
        assert [layer["id"] for layer in response.json()["layers"]] == ["classes"]
        assert tile_http[0].get(tile_url(run, "rf_score")).status_code == 404
    finally:
        tile_owner.execute(
            """INSERT INTO flood.assets
            (run_pk,bundle,filename,uri,sha256,size_bytes,role,unit,raster_metadata)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                *[
                    saved[key]
                    for key in (
                        "run_pk",
                        "bundle",
                        "filename",
                        "uri",
                        "sha256",
                        "size_bytes",
                        "role",
                        "unit",
                    )
                ],
                Jsonb(saved["raster_metadata"]),
            ),
        )
        tile_owner.commit()
