"""Small, safe file download: resumes nothing, but never leaves half-written files."""

from __future__ import annotations

import time
from pathlib import Path

import requests

USER_AGENT = "flood-susceptibility-kz/0.1 (diploma project, Astana IT University)"
TIMEOUT = (15, 300)  # connect, read (seconds)
RETRY_STATUS = {429, 500, 502, 503, 504}


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def download_file(
    url: str,
    path: Path,
    *,
    force: bool = False,
    http: requests.Session | None = None,
    retries: int = 3,
    pause_s: float = 5.0,
) -> Path:
    """Download url to path. Skips existing non-empty files unless force=True."""
    path = Path(path)
    if path.exists() and path.stat().st_size > 0 and not force:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    http = http or session()

    for attempt in range(1, retries + 1):
        try:
            with http.get(url, stream=True, timeout=TIMEOUT) as response:
                response.raise_for_status()
                with partial.open("wb") as file:
                    for chunk in response.iter_content(chunk_size=1 << 20):
                        if chunk:
                            file.write(chunk)
            partial.replace(path)
            return path
        except requests.HTTPError as exc:
            partial.unlink(missing_ok=True)
            status = exc.response.status_code if exc.response is not None else None
            if status not in RETRY_STATUS or attempt == retries:
                raise  # 404 and similar will not fix themselves
            time.sleep(pause_s * attempt)
        except requests.RequestException:
            partial.unlink(missing_ok=True)
            if attempt == retries:
                raise
            time.sleep(pause_s * attempt)
    raise AssertionError("unreachable")
