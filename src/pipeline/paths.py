"""Folder layout of the data pipeline.

data/aoi/             study areas (small, kept in Git)
data/raw/<city>/      downloaded source layers (ignored by Git)
data/interim/<city>/  layers aligned to the common grid (ignored by Git)
data/processed/       factor stacks, datasets, model outputs (ignored by Git)
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "cities.yaml"
DATA_DIR = PROJECT_ROOT / "data"
AOI_DIR = DATA_DIR / "aoi"
RAW_DIR = DATA_DIR / "raw"
INTERIM_DIR = DATA_DIR / "interim"
PROCESSED_DIR = DATA_DIR / "processed"


def raw_dir(city_id: str, root: Path = RAW_DIR) -> Path:
    return root / city_id


def interim_dir(city_id: str, root: Path = INTERIM_DIR) -> Path:
    return root / city_id
