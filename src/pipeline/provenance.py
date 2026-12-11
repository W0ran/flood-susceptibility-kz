"""Record when each source was actually downloaded.

`download` writes data/raw/<city>/provenance.json at the moment a source is
fetched: UTC time, the files it wrote and the source version. A source that was
skipped because its files were already there keeps its earlier record. Nothing
here is reconstructed from file modification times, so the catalog can tell a
real acquisition date from "not recorded".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pipeline.publish import publishing

FILE_NAME = "provenance.json"


def snapshot(folder: Path) -> dict[str, int]:
    """File name -> modification time in ns, to see which files a fetch rewrote."""
    if not folder.is_dir():
        return {}
    return {p.name: p.stat().st_mtime_ns for p in folder.iterdir() if p.is_file()}


def changed(before: dict[str, int], after: dict[str, int]) -> list[str]:
    return sorted(
        name for name, stamp in after.items() if name != FILE_NAME and before.get(name) != stamp
    )


def load(folder: Path) -> dict:
    path = Path(folder) / FILE_NAME
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def record(folder: Path, source: str, files: list[str], version: str | None = None) -> None:
    """Add or replace the record of `source` with the current UTC time."""
    if not files:
        return
    data = load(folder)
    data[source] = {
        "acquired_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": files,
        "version": version,
    }
    with publishing(Path(folder) / FILE_NAME) as tmp:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def acquired_by_file(folder: Path) -> dict[str, str]:
    """File name -> acquisition time, from provenance.json."""
    out: dict[str, str] = {}
    for item in load(folder).values():
        for name in item.get("files", []):
            out[name] = item.get("acquired_utc", "")
    return out
