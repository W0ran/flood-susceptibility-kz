from pathlib import Path

import pytest
import yaml

from pipeline.config import load_settings
from pipeline.paths import CONFIG_PATH


@pytest.fixture(scope="session")
def settings():
    return load_settings()


@pytest.fixture()
def raw_config():
    with open(CONFIG_PATH, encoding="utf-8") as file:
        return yaml.safe_load(file)


@pytest.fixture()
def write_config(tmp_path: Path):
    def _write(data: dict) -> Path:
        path = tmp_path / "cities.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        return path

    return _write
