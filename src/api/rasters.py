"""Allowlisted immutable local COGs; no remote GDAL access or model loading."""

import hashlib
import math
import os
import stat
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

import numpy as np
import rasterio
from affine import Affine
from pyproj import Transformer
from rasterio.crs import CRS
from rasterio.windows import Window

from .errors import APIError


def unavailable():
    return APIError(503, "asset_unavailable", "Verified raster asset is unavailable")


@lru_cache(maxsize=64)
def transformer(crs):
    # pyproj Transformer keeps its native transformer in thread-local storage.
    return Transformer.from_crs(4326, crs, always_xy=True)


@lru_cache(maxsize=64)
def raster_crs(crs):
    return CRS.from_user_input(crs)


class RasterStore:
    def __init__(self, settings):
        self.settings = settings
        self.cache = OrderedDict()
        self.tiles = OrderedDict()
        self.tile_bytes = 0
        self.lock = threading.Lock()

    def path(self, uri, directories=None):
        parsed = urlsplit(uri)
        if (
            parsed.scheme != "file"
            or parsed.netloc
            or parsed.query
            or parsed.fragment
            or "%00" in uri.lower()
        ):
            raise unavailable()
        path = Path(url2pathname(parsed.path))
        if not path.is_absolute() or unquote(parsed.path).startswith("//"):
            raise unavailable()
        # Windows url2pathname already decodes percent escapes; POSIX does too.
        if ".." in path.parts or "\\" in unquote(parsed.path):
            raise unavailable()
        try:
            if directories is not None and path.parent in directories:
                resolved = directories[path.parent] / path.name
                info = resolved.lstat()
                if (
                    resolved.is_symlink()
                    or getattr(info, "st_file_attributes", 0) & 0x400
                    or not stat.S_ISREG(info.st_mode)
                    or resolved.suffix.lower() != ".tif"
                ):
                    raise unavailable()
                return resolved
            resolved = path.resolve(strict=True)
            if not any(resolved.is_relative_to(root) for root in self.settings.raster_roots):
                raise unavailable()
            for part in (path, *path.parents):
                info = part.lstat()
                if part.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise unavailable()
            if resolved.suffix.lower() != ".tif" or not resolved.is_file():
                raise unavailable()
            if directories is not None:
                directories[path.parent] = resolved.parent
            return resolved
        except (OSError, ValueError):
            raise unavailable() from None

    @staticmethod
    def signature(path):
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise unavailable()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def verified_path(self, asset, context=None):
        try:
            return self._verified_path(asset, context)
        except (OSError, ValueError):
            raise unavailable() from None

    def _verified_path(self, asset, context=None):
        directories = context.setdefault("directories", {}) if context is not None else None
        path = self.path(asset["uri"], directories)
        before = self.signature(path)
        if context is not None:
            context.setdefault("signatures", {})[str(path)] = before
        if before[2] != asset["size_bytes"] or before[2] > self.settings.max_asset_bytes:
            raise unavailable()
        key = (str(path), asset["sha256"], before)
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return path
            with path.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            if checksum != asset["sha256"] or self.signature(path) != before:
                raise unavailable()
            if self.settings.asset_cache_size:
                self.cache[key] = True
                while len(self.cache) > self.settings.asset_cache_size:
                    self.cache.popitem(last=False)
        return path

    def feature_value(self, source, grid, query, cell, context):
        if not all(isinstance(source.get(key), str) for key in ("path", "sha256")):
            return None
        path = Path(source["path"])
        if (
            not path.is_absolute()
            or ".." in path.parts
            or not any(path.is_relative_to(root) for root in self.settings.raster_roots)
        ):
            return None
        try:
            uri = path.as_uri()
            verified = self.path(uri)
            asset = {
                "bundle": "factor",
                "sha256": source["sha256"],
                "uri": uri,
                "size_bytes": verified.stat().st_size,
            }
            value, row, column = self.pixel(asset, grid, query.lon, query.lat, context)
        except (APIError, OSError, ValueError):
            return None
        if cell != (row, column):
            raise unavailable()
        return value

    def pixel(self, asset, grid, longitude, latitude, context=None):
        context = context if context is not None else {}
        path = self.verified_path(asset, context)
        before = context["signatures"][str(path)]
        try:
            x, y = transformer(grid["crs"]).transform(longitude, latitude, errcheck=True)
            column_float, row_float = ~Affine(*grid["transform"]) * (x, y)
            row, column = math.floor(row_float), math.floor(column_float)
            tile_row, tile_column = (row // 128) * 128, (column // 128) * 128
            key = (
                str(path),
                asset["sha256"],
                asset.get("bundle", "maps"),
                before,
                grid["crs"],
                tuple(grid["transform"]),
                tuple(grid["shape"]),
                tile_row,
                tile_column,
            )
            with self.lock:
                if key in self.tiles:
                    self.tiles.move_to_end(key)
                    value = self.tiles[key][row - tile_row, column - tile_column]
                else:
                    data = self._read_window(path, asset, grid, row, column, tile_row, tile_column)
                    if self.signature(path) != before:
                        raise unavailable()
                    size = data.nbytes + np.ma.getmaskarray(data).nbytes
                    if size <= self.settings.tile_cache_bytes:
                        while self.tiles and (
                            self.tile_bytes + size > self.settings.tile_cache_bytes
                            or len(self.tiles) >= 1024
                        ):
                            _, old = self.tiles.popitem(last=False)
                            self.tile_bytes -= old.nbytes + np.ma.getmaskarray(old).nbytes
                        self.tiles[key] = data
                        self.tile_bytes += size
                    value = data[row - tile_row, column - tile_column]
            if np.ma.is_masked(value) or not math.isfinite(float(value)):
                raise APIError(404, "nodata", "No valid result at this point")
            if self.signature(path) != before:
                raise unavailable()
            return float(value), row, column
        except APIError:
            raise
        except Exception:
            raise unavailable() from None

    @staticmethod
    def _read_window(path, asset, grid, row, column, tile_row, tile_column):
        try:
            with (
                rasterio.Env(
                    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                    GDAL_PAM_ENABLED="NO",
                    GDAL_VRT_ENABLE_PYTHON="NO",
                    CPL_VSIL_CURL_ALLOWED_EXTENSIONS="",
                ),
                rasterio.open(path, driver="GTiff", sharing=False) as source,
            ):
                if (
                    source.count != 1
                    or source.crs != raster_crs(grid["crs"])
                    or source.transform != Affine(*grid["transform"])
                    or list(source.shape) != grid["shape"]
                    or (
                        asset.get("bundle", "maps") == "maps"
                        and source.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG"
                    )
                ):
                    raise unavailable()
                if not (0 <= row < source.height and 0 <= column < source.width):
                    raise APIError(404, "outside_coverage", "Point is outside the result grid")
                return source.read(1, window=Window(tile_column, tile_row, 128, 128), masked=True)
        except APIError:
            raise
        except Exception:
            raise unavailable() from None

    def export_stream(self, asset):
        path = self.verified_path(asset)
        stream = path.open("rb")
        # Open before headers; immutable operator-managed roots remain mandatory.
        if os.fstat(stream.fileno()).st_size != asset["size_bytes"]:
            stream.close()
            raise unavailable()
        return stream
