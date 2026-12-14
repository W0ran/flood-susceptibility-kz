import hashlib
import json
import multiprocessing
import threading
from concurrent.futures import ProcessPoolExecutor, TimeoutError
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from queue import Empty, LifoQueue
from typing import Any
from urllib.parse import urlencode

import morecantile
import numpy as np
import rasterio
from affine import Affine
from PIL import Image
from psycopg import Connection
from rasterio.crs import CRS
from rasterio.env import set_gdal_config
from rio_tiler.errors import TileOutsideBounds
from rio_tiler.io import Reader

from ..config import Settings
from ..errors import APIError
from ..rasters import RasterStore, unavailable
from ..services import assets, selected_run, version
from .cache import CachedTile, TileCache
from .schemas import Layer, Layers, Legend, LegendEntry, ResultQuery, TileJSON, TileQuery

Record = dict[str, Any]
DatabaseConnection = Connection[Record]
WEB_MERCATOR = morecantile.tms.get("WebMercatorQuad")


@dataclass(frozen=True)
class TileContext:
    run: Record
    asset: Record
    mask: Record
    legend: list[LegendEntry]


@dataclass
class ReaderSlot:
    identity: str = ""
    source: Reader | None = None
    mask: Reader | None = None

    def close(self) -> None:
        for reader in (self.source, self.mask):
            if reader is not None:
                reader.close()
                reader.dataset.close()
        self.source = self.mask = None
        self.identity = ""


class TileService:
    def __init__(self, settings: Settings, rasters: RasterStore, worker_mode: bool = False) -> None:
        self.settings = settings
        self.rasters = rasters
        self.cache = TileCache(settings.xyz_cache_bytes, settings.xyz_cache_entries)
        self.readers: LifoQueue[ReaderSlot] = LifoQueue(settings.xyz_render_workers)
        for _ in range(settings.xyz_render_workers):
            self.readers.put(ReaderSlot())
        set_gdal_config("GDAL_CACHEMAX", 32_000_000)
        self.worker_mode = worker_mode
        self.executor: ProcessPoolExecutor | None = None
        self.start_lock = threading.Lock()
        self.jobs = threading.BoundedSemaphore(64)

    def start(self) -> None:
        from .workers import initialize_renderer, renderer_ready

        if self.worker_mode:
            return
        with self.start_lock:
            if self.executor is not None:
                return
            settings = self.settings.model_dump(mode="json")
            settings.update(database_url="", xyz_render_workers=1, xyz_cache_bytes=0)
            context = multiprocessing.get_context("spawn")
            barrier = context.Barrier(self.settings.xyz_render_workers)
            executor = ProcessPoolExecutor(
                max_workers=self.settings.xyz_render_workers,
                mp_context=context,
                initializer=initialize_renderer,
                initargs=(settings, barrier),
            )
            try:
                ready = [
                    executor.submit(renderer_ready) for _ in range(self.settings.xyz_render_workers)
                ]
                for future in ready:
                    future.result(timeout=45)
            except BaseException:
                executor.shutdown(wait=True, cancel_futures=True)
                raise APIError(503, "tile_unavailable", "Tile workers are unavailable") from None
            self.executor = executor

    def ready(self) -> None:
        if self.executor is None or self.executor._broken:
            raise APIError(503, "tile_unavailable", "Tile workers are unavailable")

    def close(self) -> None:
        if self.executor is not None:
            self.executor.shutdown(wait=True, cancel_futures=True)
            self.executor = None
        slots: list[ReaderSlot] = []
        try:
            for _ in range(self.readers.maxsize):
                slot = self.readers.get(timeout=10)
                slots.append(slot)
                slot.close()
        finally:
            for slot in slots:
                self.readers.put(slot)

    def validate_query(self, query: TileQuery) -> None:
        if query.tile_size not in self.settings.xyz_tile_sizes:
            raise APIError(422, "invalid_tile_size", "Tile size is disabled by configuration")

    def validate_xyz(self, x: int, y: int, z: int) -> None:
        if not self.settings.xyz_min_zoom <= z <= self.settings.xyz_max_zoom:
            raise APIError(422, "invalid_zoom", "Zoom is outside the configured range")
        if not 0 <= x < 2**z or not 0 <= y < 2**z:
            raise APIError(422, "invalid_tile", "XYZ coordinates are outside the tile matrix")

    def context(self, conn: DatabaseConnection, city: str, query: TileQuery) -> TileContext:
        self.validate_query(query)
        run = selected_run(conn, city, query.data_kind, query.run_id)
        registered = assets(conn, run)
        asset = registered.get(("maps", query.layer + ".tif"))
        mask = registered.get(("maps", "valid.tif"))
        if asset is None or mask is None:
            raise APIError(404, "layer_unavailable", "Selected result has no registered layer")
        expected_unit = "susceptibility_class" if query.layer == "classes" else "class_1_rf_score"
        if (
            asset["unit"] != expected_unit
            or mask["unit"] != "eligibility"
            or run["output_space"] != "class_1_rf_score"
        ):
            raise unavailable()
        rows = conn.execute(
            "SELECT * FROM flood.class_statistics WHERE run_pk=%s ORDER BY class_id",
            (run["run_pk"],),
        ).fetchall()
        legend = [LegendEntry(**{k: row[k] for k in LegendEntry.model_fields}) for row in rows]
        if len(legend) != 5:
            raise unavailable()
        return TileContext(run, asset, mask, legend)

    @staticmethod
    def inspect(source: Any, run: Record, asset: Record) -> None:
        grid = run["grid_definition"]
        recorded = asset["raster_metadata"]
        if (
            source.count != 1
            or bool(source.gcps[0])
            or source.crs != CRS.from_user_input(grid["crs"])
            or source.transform != Affine(*grid["transform"])
            or list(source.shape) != grid["shape"]
            or source.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG"
            or recorded is None
            or source.dtypes[0] != recorded["dtype"]
            or source.nodata != recorded["nodata"]
        ):
            raise unavailable()

    def verified(self, context: TileContext) -> tuple[Path, Path, tuple, tuple]:
        try:
            request_context: Record = {}
            path = self.rasters.verified_path(context.asset, request_context)
            mask = self.rasters.verified_path(context.mask, request_context)
            return (path, mask, self.rasters.signature(path), self.rasters.signature(mask))
        except (OSError, ValueError):
            raise unavailable() from None

    def unchanged(self, path: Path, expected: tuple) -> bool:
        try:
            return self.rasters.signature(path) == expected
        except OSError:
            return False

    @staticmethod
    def policy(layer: str) -> tuple[str, str]:
        return (
            ("nearest", "nearest COG overviews")
            if layer == "classes"
            else ("bilinear", "average COG overviews; bilinear warp, display only")
        )

    def url(self, path: str, query: dict[str, Any]) -> str:
        return self.settings.xyz_public_base_url.rstrip("/") + path + "?" + urlencode(query)

    def links(self, context: TileContext, query: TileQuery) -> tuple[str, str, str]:
        city = context.run["city_id"]
        selection = {"run_id": context.run["run_id"], "data_kind": query.data_kind}
        parameters = {**selection, "layer": query.layer, "tile_size": query.tile_size}
        return (
            self.url(f"/tiles/{city}/{{z}}/{{x}}/{{y}}.png", parameters),
            self.url(f"/api/v1/tiles/{city}/tilejson.json", parameters),
            self.url(f"/api/v1/tiles/{city}/legend", selection),
        )

    def tilejson(self, context: TileContext, query: TileQuery) -> TileJSON:
        path, mask, _, _ = self.verified(context)
        self.validate_headers(context, path, mask)
        tile, _, legend = self.links(context, query)
        resampling, overview = self.policy(query.layer)
        return TileJSON(
            name=f"{context.run['city_id']}: {query.layer}",
            tiles=[tile],
            bounds=context.run["bbox"],
            minzoom=self.settings.xyz_min_zoom,
            maxzoom=self.settings.xyz_max_zoom,
            result_version=version(context.run),
            layer=query.layer,
            tile_size=query.tile_size,
            legend=legend,
            unit=context.asset["unit"],
            resampling=resampling,
            overview_policy=overview,
        )

    def layers(self, conn: DatabaseConnection, city: str, query: ResultQuery) -> Layers:
        run = selected_run(conn, city, query.data_kind, query.run_id)
        available: list[Layer] = []
        for layer in ("classes", "rf_score"):
            tile_query = TileQuery(run_id=run["run_id"], data_kind=query.data_kind, layer=layer)
            try:
                context = self.context(conn, city, tile_query)
            except APIError as exc:
                if exc.code == "layer_unavailable":
                    continue
                raise
            path, mask, _, _ = self.verified(context)
            self.validate_headers(context, path, mask)
            _, tilejson, legend = self.links(context, tile_query)
            resampling, overview = self.policy(layer)
            available.append(
                Layer(
                    id=layer,
                    unit=context.asset["unit"],
                    resampling=resampling,
                    overview_policy=overview,
                    tilejson=tilejson,
                    legend=legend,
                )
            )
        return Layers(
            version=version(run),
            minzoom=self.settings.xyz_min_zoom,
            maxzoom=self.settings.xyz_max_zoom,
            tile_sizes=self.settings.xyz_tile_sizes,
            layers=available,
        )

    def legend(self, conn: DatabaseConnection, city: str, query: ResultQuery) -> Legend:
        run = selected_run(conn, city, query.data_kind, query.run_id)
        rows = conn.execute(
            "SELECT * FROM flood.class_statistics WHERE run_pk=%s ORDER BY class_id",
            (run["run_pk"],),
        ).fetchall()
        return Legend(
            version=version(run),
            classes=[LegendEntry(**{k: row[k] for k in LegendEntry.model_fields}) for row in rows],
        )

    def validate_headers(self, context: TileContext, path: Path, mask: Path) -> None:
        try:
            with (
                self.environment(),
                rasterio.open(path, driver="GTiff") as source,
                rasterio.open(mask, driver="GTiff") as validity,
            ):
                self.inspect(source, context.run, context.asset)
                self.inspect(validity, context.run, context.mask)
        except APIError:
            raise
        except Exception:
            raise unavailable() from None

    @staticmethod
    def environment() -> rasterio.Env:
        return rasterio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            GDAL_PAM_ENABLED="NO",
            GDAL_VRT_ENABLE_PYTHON="NO",
            GDAL_NUM_THREADS="1",
            CPL_VSIL_CURL_ALLOWED_EXTENSIONS="",
        )

    @staticmethod
    def colourize(values: np.ndarray, valid: np.ndarray, context: TileContext, layer: str) -> bytes:
        colours = np.array(
            [[0, 0, 0, 0]]
            + [
                [int(entry.colour[i : i + 2], 16) for i in (1, 3, 5)] + [255]
                for entry in context.legend
            ],
            dtype="uint8",
        )
        if layer == "classes":
            valid = valid & np.isin(values, [1, 2, 3, 4, 5])
            indices = np.where(valid, values, 0).astype("uint8")
        else:
            valid = valid & np.isfinite(values) & (values >= 0) & (values <= 1)
            boundaries = np.array([c.upper_bound for c in context.legend[:-1]])
            indices = np.where(valid, np.searchsorted(boundaries, values, side="left") + 1, 0)
        rgba = colours[indices]
        stream = BytesIO()
        Image.fromarray(rgba).save(stream, format="PNG", compress_level=3)
        return stream.getvalue()

    def render_local(
        self, context: TileContext, query: TileQuery, path: Path, mask: Path, x: int, y: int, z: int
    ) -> bytes:
        try:
            slot = self.readers.get(timeout=5)
        except Empty:
            raise APIError(503, "tile_busy", "Tile processing capacity is exhausted") from None
        try:
            identity = hashlib.sha256(
                json.dumps(
                    {
                        "run": version(context.run).model_dump(),
                        "grid": context.run["grid_definition"],
                        "asset": [
                            str(path),
                            context.asset["sha256"],
                            context.asset["raster_metadata"],
                            self.rasters.signature(path),
                        ],
                        "mask": [
                            str(mask),
                            context.mask["sha256"],
                            context.mask["raster_metadata"],
                            self.rasters.signature(mask),
                        ],
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            with self.environment():
                if slot.identity != identity:
                    slot.close()
                    source = rasterio.open(path, driver="GTiff", sharing=False)
                    try:
                        self.inspect(source, context.run, context.asset)
                        slot.source = Reader(str(path), dataset=source)
                    except BaseException:
                        source.close()
                        raise
                    validity = rasterio.open(mask, driver="GTiff", sharing=False)
                    try:
                        self.inspect(validity, context.run, context.mask)
                        slot.mask = Reader(str(mask), dataset=validity)
                    except BaseException:
                        validity.close()
                        raise
                    slot.identity = identity
                resampling, _ = self.policy(query.layer)
                image = slot.source.tile(
                    x,
                    y,
                    z,
                    tilesize=query.tile_size,
                    resampling_method=resampling,
                    reproject_method=resampling,
                    vrt_options={"warp_mem_limit": 32},
                )
                eligible = slot.mask.tile(
                    x,
                    y,
                    z,
                    tilesize=query.tile_size,
                    resampling_method="nearest",
                    reproject_method="nearest",
                    vrt_options={"warp_mem_limit": 32},
                )
                valid = (image.mask > 0) & (eligible.mask > 0) & (eligible.data[0] == 1)
                return self.colourize(image.data[0], valid, context, query.layer)
        except TileOutsideBounds:
            return self.colourize(
                np.zeros((query.tile_size, query.tile_size), dtype="uint8"),
                np.zeros((query.tile_size, query.tile_size), dtype=bool),
                context,
                query.layer,
            )
        except APIError:
            slot.close()
            raise
        except Exception:
            slot.close()
            raise unavailable() from None
        finally:
            self.readers.put(slot)

    def render(
        self, context: TileContext, query: TileQuery, path: Path, mask: Path, x: int, y: int, z: int
    ) -> bytes:
        from .workers import render_tile

        if self.worker_mode:
            return self.render_local(context, query, path, mask, x, y, z)
        self.start()
        self.ready()
        if not self.jobs.acquire(blocking=False):
            raise APIError(503, "tile_busy", "Tile processing capacity is exhausted")
        run_keys = set(version(context.run).model_dump()) - {
            "city",
            "boundaries",
            "boundaries_truncated",
            "score_semantics",
        }
        run = {key: value for key, value in context.run.items() if key in run_keys}
        run.update(city_id=context.run["city_id"], grid_definition=context.run["grid_definition"])
        compact = TileContext(
            run,
            {
                "sha256": context.asset["sha256"],
                "raster_metadata": context.asset["raster_metadata"],
            },
            {"sha256": context.mask["sha256"], "raster_metadata": context.mask["raster_metadata"]},
            context.legend,
        )
        try:
            future = self.executor.submit(
                render_tile, compact, query, str(path), str(mask), x, y, z
            )
        except Exception:
            self.jobs.release()
            raise unavailable() from None
        future.add_done_callback(lambda _: self.jobs.release())
        try:
            return future.result(timeout=10)
        except APIError:
            raise
        except TimeoutError:
            future.cancel()
            raise APIError(503, "tile_busy", "Tile processing capacity is exhausted") from None
        except Exception:
            raise unavailable() from None

    def tile(
        self, context: TileContext, query: TileQuery, x: int, y: int, z: int
    ) -> tuple[CachedTile, str]:
        self.validate_xyz(x, y, z)
        path, mask, signature, mask_signature = self.verified(context)
        identity = {
            "contract": "tg26-v1",
            "version": version(context.run).model_dump(),
            "bundle": context.run["bundle_sha256"],
            "grid": context.run["grid_definition"],
            "asset": [
                context.asset["sha256"],
                str(path),
                signature,
                context.asset["raster_metadata"],
            ],
            "mask": [
                context.mask["sha256"],
                str(mask),
                mask_signature,
                context.mask["raster_metadata"],
            ],
            "legend": [c.model_dump() for c in context.legend],
            "layer": query.layer,
            "resampling": self.policy(query.layer),
            "xyz": [z, x, y],
            "size": query.tile_size,
            "png_compression": 3,
        }
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()

        def create() -> bytes:
            png = self.render(context, query, path, mask, x, y, z)
            if not self.unchanged(path, signature) or not self.unchanged(mask, mask_signature):
                raise unavailable()
            return png

        tile, status = self.cache.get_or_create(key, create)
        if not self.unchanged(path, signature) or not self.unchanged(mask, mask_signature):
            raise unavailable()
        return tile, status
