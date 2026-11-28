"""Loads config.yaml once."""
from functools import lru_cache
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
DATA_DIR = REPO_DIR / "data"


@lru_cache
def get_config() -> dict:
    with open(BACKEND_DIR / "config.yaml") as f:
        return yaml.safe_load(f)
