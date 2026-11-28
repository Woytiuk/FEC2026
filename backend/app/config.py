"""Loads config.yaml once and resolves data paths."""
import os
from functools import lru_cache
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
DATA_DIR = Path(os.environ.get("WILDFIRE_DATA_DIR", REPO_DIR / "data"))


@lru_cache
def get_config() -> dict:
    with open(BACKEND_DIR / "config.yaml") as f:
        return yaml.safe_load(f)


def get_region(code: str) -> dict:
    regions = get_config()["regions"]
    if code not in regions:
        raise KeyError(f"unknown region '{code}', expected one of {sorted(regions)}")
    return regions[code]
