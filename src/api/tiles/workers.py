import multiprocessing
import os
import threading
from pathlib import Path
from typing import Any

renderer: Any = None


def exit_with_parent(parent: Any) -> None:
    parent.join()
    os._exit(0)


def initialize_renderer(settings: dict[str, Any], barrier: Any) -> None:
    global renderer
    os.environ["NUMEXPR_MAX_THREADS"] = "1"
    os.environ["GDAL_NUM_THREADS"] = "1"
    parent = multiprocessing.parent_process()
    if parent is not None:
        threading.Thread(target=exit_with_parent, args=(parent,), daemon=True).start()
    from multiprocessing.util import Finalize

    from ..config import Settings
    from ..rasters import RasterStore
    from .service import TileService

    configuration = Settings(**settings)
    renderer = TileService(configuration, RasterStore(configuration), worker_mode=True)
    Finalize(None, renderer.close, exitpriority=10)
    barrier.wait(timeout=30)


def renderer_ready() -> int:
    return os.getpid()


def render_tile(context: Any, query: Any, path: str, mask: str, x: int, y: int, z: int) -> bytes:
    return renderer.render_local(context, query, Path(path), Path(mask), x, y, z)
