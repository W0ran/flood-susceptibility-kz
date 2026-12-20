import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.postgis


def test_web_browser_e2e(web_http: tuple, web_data: dict, tmp_path: Path) -> None:
    if os.environ.get("TG28_RUN_BROWSER_E2E") != "1":
        pytest.skip("Set TG28_RUN_BROWSER_E2E=1 after npm ci and playwright install")
    project = Path(__file__).parents[2] / "src/web"
    fixture = tmp_path / "synthetic-browser-fixtures.json"
    fixture.write_text(
        json.dumps(
            {
                "notice": "SYNTHETIC SOFTWARE TEST; not city predictions",
                "scenes": web_data["scenes"],
                "point": web_data["point"],
            }
        ),
        encoding="utf-8",
    )
    environment = os.environ.copy()
    for key in list(environment):
        if key in {"PGPASSWORD", "FLOOD_DATABASE_URL", "TG28_TEST_DATABASE_URL"} or key.startswith(
            ("TG24_", "TG25_", "TG26_", "TG28_READER", "FLOOD_API_")
        ):
            environment.pop(key)
    environment.update(
        WEB_API_PROXY_TARGET=web_http[0],
        TG28_BROWSER_FIXTURE_JSON=str(fixture),
        VITE_ENABLE_SYNTHETIC_TESTS="true",
        VITE_BASEMAP_ENABLED="false",
    )
    command = "npm.cmd" if os.name == "nt" else "npm"
    arguments = [command, "run", "test:e2e"]
    project_name = os.environ.get("TG28_BROWSER_PROJECT")
    if project_name in {"chromium", "firefox", "webkit"}:
        arguments.extend(["--", "--project=" + project_name])
    completed = subprocess.run(
        arguments,
        cwd=project,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    assert completed.returncode == 0, (completed.stdout + completed.stderr)[-18000:]
