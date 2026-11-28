"""The Alberta 1 km grid and the arrays built onto it (see build.py).

Everything lives in data/processed/ab/grid/:
  grid.json             transform, shape, CRS, dates, lat/lon bounds, flammability table
  static.npz            mask, flammability, density, water_prox, fuel_frac_<code>, since_burn,
                        since_harvest, burned_frac, prefire_burned
  daily_<var>.npy       (days, rows, cols) float16 for fwi, isi, bui, ffmc, ewfi; uint8 for fdr
  burn_prob.npy         (days, rows, cols) float16 model burn likelihood
  hazard.npy, risk.npy  (days, rows, cols) float16 area hazard and risk, 0-100 (area.py)
  fire_dist_km.npy      (days, rows, cols) km to the nearest active fire; fire_id.npy which fire
  fires.geojson         2024 NBAC perimeters for Alberta with start / end dates
  roads.pkl             road graph edges for routing
  model.json            burn-likelihood model coefficients and validation scores
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from affine import Affine
from pyproj import Transformer

from ..config import DATA_DIR

DAILY_VARS = ("fwi", "isi", "bui", "ffmc", "fdr", "ewfi")


class GridNotBuilt(RuntimeError):
    pass


def grid_dir() -> Path:
    return DATA_DIR / "processed" / "ab" / "grid"


class Grid:
    def __init__(self, d: Path):
        if not (d / "grid.json").exists():
            raise GridNotBuilt(f"Alberta grid not built (expected {d / 'grid.json'}); "
                               "run: python -m app.alberta.build --sim-dir <sim_2024_30day>")
        self.dir = d
        self.meta = json.loads((d / "grid.json").read_text())
        self.transform = Affine(*self.meta["transform"])
        self.rows, self.cols = self.meta["shape"]
        self.crs = self.meta["crs"]
        self.dates: list[str] = self.meta["dates"]
        st = np.load(d / "static.npz")
        self.static = {k: st[k] for k in st.files}
        self.mask = self.static["mask"].astype(bool)
        self._daily = {}
        self._to_grid = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)
        self._to_ll = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)

    # ------------------------------------------------------------ arrays
    def daily(self, var: str) -> np.ndarray:
        if var not in self._daily:
            path = self.dir / (f"daily_{var}.npy" if var in DAILY_VARS else f"{var}.npy")
            if not path.exists():
                raise GridNotBuilt(f"missing {path}")
            self._daily[var] = np.load(path, mmap_mode="r")
        return self._daily[var]

    def day_index(self, date: str) -> int:
        if date not in self.dates:
            raise KeyError(f"date {date} not in the sim window {self.dates[0]}..{self.dates[-1]}")
        return self.dates.index(date)

    def layer(self, name: str, date: str | None) -> np.ndarray:
        """2-D float32 array for a named layer (static layers ignore the date)."""
        if name in self.static:
            return self.static[name].astype(np.float32)
        return np.asarray(self.daily(name)[self.day_index(date)], dtype=np.float32)

    # ------------------------------------------------------------ coordinates
    def xy_to_rc(self, x, y):
        col, row = ~self.transform * (np.asarray(x), np.asarray(y))
        return np.floor(row).astype(int), np.floor(col).astype(int)

    def latlon_to_rc(self, lat, lon):
        x, y = self._to_grid.transform(lon, lat)
        return self.xy_to_rc(x, y)

    def rc_to_latlon(self, row, col):
        x, y = self.transform * (np.asarray(col) + 0.5, np.asarray(row) + 0.5)
        lon, lat = self._to_ll.transform(x, y)
        return lat, lon

    def inside(self, row, col) -> bool:
        return 0 <= row < self.rows and 0 <= col < self.cols

    def window_rc(self, row: int, col: int, radius_km: float):
        """Slices for a square window of about radius_km around a cell, plus a circular mask."""
        r = int(round(radius_km * 1000 / self.meta["cell_m"]))
        r0, r1 = max(row - r, 0), min(row + r + 1, self.rows)
        c0, c1 = max(col - r, 0), min(col + r + 1, self.cols)
        yy, xx = np.mgrid[r0:r1, c0:c1]
        circle = (yy - row) ** 2 + (xx - col) ** 2 <= r * r
        return (slice(r0, r1), slice(c0, c1)), circle


@lru_cache
def get_grid() -> Grid:
    return Grid(grid_dir())
