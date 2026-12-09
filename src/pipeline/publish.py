"""Write outputs so that a half-written file never looks like a finished one.

Every raster or vector output is written to a temporary file next to its target,
closed, checked, and only then moved into place with os.replace (atomic on the
same disk). If anything fails, the temporary file is removed and the previous
valid output, if there was one, stays untouched.

A file that exists is not trusted by itself: `is_valid_raster` opens it and reads
its last block, so a truncated GeoTIFF from an interrupted run is downloaded again.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import rasterio
from rasterio.windows import Window


def temp_path(target: Path) -> Path:
    """Temporary name in the same folder, with the same extension (GDAL needs it)."""
    return target.with_name(f".{target.stem}.tmp{target.suffix}")


def is_valid_raster(path: Path) -> bool:
    """True if the file opens as a raster and its first and last blocks can be read."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with rasterio.open(path) as src:
            if src.count < 1 or src.width < 1 or src.height < 1:
                return False
            src.read(1, window=Window(0, 0, 1, 1))
            src.read(1, window=Window(src.width - 1, src.height - 1, 1, 1))
    except Exception:
        return False
    return True


@contextmanager
def publishing(target: Path, check: Callable[[Path], bool] | None = None) -> Iterator[Path]:
    """Yield a temporary path; on success check it and move it to `target`.

    with publishing(out) as tmp:
        with rasterio.open(tmp, "w", **profile) as dst:
            dst.write(data)
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_path(target)
    tmp.unlink(missing_ok=True)
    try:
        yield tmp
        if check is not None and not check(tmp):
            raise RuntimeError(f"{target.name}: written file failed the check, not published")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def write_raster(target: Path, data, profile: dict) -> Path:
    """Write a (bands, rows, cols) or (rows, cols) array as a raster, atomically."""
    with publishing(target, check=is_valid_raster) as tmp:
        with rasterio.open(tmp, "w", **profile) as dst:
            if data.ndim == 2:
                dst.write(data, 1)
            else:
                dst.write(data)
    return Path(target)
