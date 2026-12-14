import hashlib
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, TimeoutError
from dataclasses import dataclass

from ..errors import APIError


@dataclass(frozen=True)
class CachedTile:
    png: bytes
    etag: str


class TileCache:
    def __init__(self, max_bytes: int, max_entries: int, max_pending: int = 64) -> None:
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self.max_pending = max_pending
        self.entries: OrderedDict[str, CachedTile] = OrderedDict()
        self.pending: dict[str, Future[CachedTile]] = {}
        self.lock = threading.Lock()
        self.size_bytes = 0
        self.hits = self.misses = self.coalesced = self.evictions = 0

    @staticmethod
    def cost(key: str, tile: CachedTile) -> int:
        return len(key) + len(tile.png) + len(tile.etag) + 256

    def get_or_create(self, key: str, render: Callable[[], bytes]) -> tuple[CachedTile, str]:
        with self.lock:
            if key in self.entries:
                self.hits += 1
                self.entries.move_to_end(key)
                return self.entries[key], "HIT"
            future = self.pending.get(key)
            owner = future is None
            if owner:
                if len(self.pending) >= self.max_pending:
                    raise APIError(503, "tile_busy", "Tile processing capacity is exhausted")
                future = Future()
                self.pending[key] = future
                self.misses += 1
            else:
                self.coalesced += 1
        if not owner:
            try:
                return future.result(timeout=10), "COALESCED"
            except TimeoutError:
                raise APIError(503, "tile_busy", "Tile processing capacity is exhausted") from None
        try:
            png = render()
            tile = CachedTile(png, '"' + hashlib.sha256(key.encode() + png).hexdigest() + '"')
            cost = self.cost(key, tile)
            with self.lock:
                if cost <= self.max_bytes and self.max_entries > 0:
                    while self.entries and (
                        self.size_bytes + cost > self.max_bytes
                        or len(self.entries) >= self.max_entries
                    ):
                        old_key, old_tile = self.entries.popitem(last=False)
                        self.size_bytes -= self.cost(old_key, old_tile)
                        self.evictions += 1
                    self.entries[key] = tile
                    self.size_bytes += cost
                future.set_result(tile)
            return tile, "MISS"
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                self.pending.pop(key, None)

    def snapshot(self) -> dict[str, int]:
        with self.lock:
            return {
                "entries": len(self.entries),
                "bytes": self.size_bytes,
                "pending": len(self.pending),
                "hits": self.hits,
                "misses": self.misses,
                "coalesced": self.coalesced,
                "evictions": self.evictions,
            }
