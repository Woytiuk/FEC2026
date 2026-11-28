"""Stage 2: Map Processing (case part 2.1).

Filters data layers onto a common grid, then runs a Monte Carlo cellular-automaton
spread model. Each step is one hour. A burning cell ignites a neighbour with
probability  base * fuel * wind_factor * slope_factor.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import get_config
from .data_loader import parse_wkt_box

# 8-neighbour offsets (d_row, d_col); row 0 is the north edge.
DIRECTIONS = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]
WIND_K = 0.04  # per km/h; at 30 km/h downwind spread is ~3.3x, upwind ~0.3x
SLOPE_K = 2.0  # uphill spread boost per unit rise/run


@dataclass
class Grid:
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    rows: int
    cols: int

    @classmethod
    def from_bbox(cls, bbox: dict, cell_km: float | None = None) -> "Grid":
        """Grid over a lat/lon box with roughly square cells of cell_km."""
        cfg = get_config()["grid"]
        cell_km = cell_km or cfg["default_cell_km"]
        mid = np.radians((bbox["lat_min"] + bbox["lat_max"]) / 2)
        rows = max(1, round((bbox["lat_max"] - bbox["lat_min"]) * 111 / cell_km))
        cols = max(1, round((bbox["lon_max"] - bbox["lon_min"]) * 111 * np.cos(mid) / cell_km))
        if rows * cols > cfg["max_cells"]:
            raise ValueError(f"grid of {rows}x{cols} cells exceeds max_cells={cfg['max_cells']}; "
                             "use a smaller area of interest or a larger cell_km")
        return cls(bbox["lat_min"], bbox["lat_max"], bbox["lon_min"], bbox["lon_max"], rows, cols)

    def centres(self) -> tuple[np.ndarray, np.ndarray]:
        """Lat and lon of every cell centre, each shaped (rows, cols)."""
        lats = self.lat_max - (np.arange(self.rows) + 0.5) * (self.lat_max - self.lat_min) / self.rows
        lons = self.lon_min + (np.arange(self.cols) + 0.5) * (self.lon_max - self.lon_min) / self.cols
        return np.meshgrid(lats, lons, indexing="ij")

    def contains(self, lat: float, lon: float) -> bool:
        return self.lat_min <= lat <= self.lat_max and self.lon_min <= lon <= self.lon_max

    def cell(self, lat: float, lon: float) -> tuple[int, int]:
        r = int((self.lat_max - lat) / (self.lat_max - self.lat_min) * self.rows)
        c = int((lon - self.lon_min) / (self.lon_max - self.lon_min) * self.cols)
        return min(max(r, 0), self.rows - 1), min(max(c, 0), self.cols - 1)

    def cell_size_m(self) -> tuple[float, float]:
        mid = np.radians((self.lat_min + self.lat_max) / 2)
        dy = (self.lat_max - self.lat_min) / self.rows * 111_000
        dx = (self.lon_max - self.lon_min) / self.cols * 111_000 * np.cos(mid)
        return dy, dx

    def bounds(self) -> list[list[float]]:
        return [[self.lat_min, self.lon_min], [self.lat_max, self.lon_max]]


def resample(raster: np.ndarray, extent: dict, grid: Grid, fill: float = 0.0) -> np.ndarray:
    """Nearest-neighbour resample of a raster (row 0 = north) onto the grid."""
    lat, lon = grid.centres()
    rows, cols = raster.shape
    r = np.floor((extent["lat_max"] - lat) / (extent["lat_max"] - extent["lat_min"]) * rows).astype(int)
    c = np.floor((lon - extent["lon_min"]) / (extent["lon_max"] - extent["lon_min"]) * cols).astype(int)
    inside = (r >= 0) & (r < rows) & (c >= 0) & (c < cols)
    out = np.full(lat.shape, fill, dtype=float)
    out[inside] = raster[r[inside], c[inside]]
    return out


def filter_layers(grid: Grid, rasters: dict, burn_wkts: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Resample rasters onto the grid. Returns (effective fuel, elevation): non-fuel
    cells stay 0 and past burns (firebreaks) have their fuel load reduced."""
    fuel = resample(rasters["fuel"], rasters["extent"], grid, fill=0.0)
    elevation = resample(rasters["elevation"], rasters["extent"], grid, fill=0.0)
    for wkt in burn_wkts:
        lon0, lat0, lon1, lat1 = parse_wkt_box(wkt)
        if lat1 < grid.lat_min or lat0 > grid.lat_max or lon1 < grid.lon_min or lon0 > grid.lon_max:
            continue  # burn is outside this grid
        r0, c0 = grid.cell(lat1, lon0)
        r1, c1 = grid.cell(lat0, lon1)
        fuel[r0 : r1 + 1, c0 : c1 + 1] *= 0.2
    return fuel, elevation


def _shift(a: np.ndarray, dr: int, dc: int, fill=0) -> np.ndarray:
    """out[r, c] = a[r - dr, c - dc] (value of the source cell for spread in direction (dr, dc))."""
    out = np.full_like(a, fill)
    rows, cols = a.shape
    rs, re = max(dr, 0), rows + min(dr, 0)
    cs, ce = max(dc, 0), cols + min(dc, 0)
    out[rs:re, cs:ce] = a[rs - dr : re - dr, cs - dc : ce - dc]
    return out


def spread_probabilities(grid: Grid, fuel: np.ndarray, elevation: np.ndarray,
                         wind_speed: float, wind_dir: float, base: float) -> list[np.ndarray]:
    """For each direction, probability that a burning source ignites the target cell."""
    dy, dx = grid.cell_size_m()
    wind_to = np.radians((wind_dir + 180) % 360)  # wind_dir is where the wind blows FROM
    probs = []
    for dr, dc in DIRECTIONS:
        bearing = np.arctan2(dc, -dr)  # 0 = north, clockwise
        wind_f = np.exp(WIND_K * wind_speed * np.cos(bearing - wind_to))
        run = np.hypot(dr * dy, dc * dx)
        rise = elevation - _shift(elevation, dr, dc, fill=np.nan)
        slope_f = np.exp(SLOPE_K * np.nan_to_num(rise / run))
        diag = 1 / np.sqrt(2) if dr and dc else 1.0  # diagonal neighbours are farther
        probs.append(np.clip(base * fuel * wind_f * slope_f * diag, 0, 1))
    return probs


def simulate_spread(grid: Grid, fuel: np.ndarray, elevation: np.ndarray, ignition: tuple[float, float],
                    wind_speed: float, wind_dir: float, runs: int | None = None,
                    max_steps: int | None = None, seed: int | None = 0) -> dict[str, np.ndarray]:
    """Monte Carlo spread. Returns burn_probability (0-1) and mean arrival_hours (inf = never)."""
    sim = get_config()["simulation"]
    runs = runs or sim["monte_carlo_runs"]
    max_steps = max_steps or sim["max_steps"]
    probs = spread_probabilities(grid, fuel, elevation, wind_speed, wind_dir, sim["base_spread_prob"])
    rng = np.random.default_rng(seed)
    ir, ic = grid.cell(*ignition)

    burnt_count = np.zeros(fuel.shape)
    arrival_sum = np.zeros(fuel.shape)
    for _ in range(runs):
        burnt = np.zeros(fuel.shape, dtype=bool)
        arrival = np.full(fuel.shape, np.inf)
        burning = np.zeros(fuel.shape, dtype=bool)
        burning[ir, ic] = burnt[ir, ic] = True
        arrival[ir, ic] = 0
        for step in range(1, max_steps + 1):
            if not burning.any():
                break
            new = np.zeros(fuel.shape, dtype=bool)
            for (dr, dc), p in zip(DIRECTIONS, probs):
                src = _shift(burning, dr, dc, fill=False)
                new |= src & (rng.random(fuel.shape) < p)
            new &= ~burnt
            burnt |= new
            arrival[new] = step
            burning = new
        burnt_count += burnt
        arrival_sum += np.where(burnt, arrival, 0)

    burn_probability = burnt_count / runs
    with np.errstate(invalid="ignore", divide="ignore"):
        arrival_hours = np.where(burnt_count > 0, arrival_sum / burnt_count, np.inf)
    return {"burn_probability": burn_probability, "arrival_hours": arrival_hours}


def attach_pois(grid: Grid, pois: list[dict], spread: dict[str, np.ndarray]) -> list[dict]:
    """Add burn_prob and arrival_hours from each POI's grid cell."""
    out = []
    for poi in pois:
        r, c = grid.cell(poi["lat"], poi["lon"])
        arr = float(spread["arrival_hours"][r, c])
        out.append({**poi, "cell": [r, c], "burn_prob": float(spread["burn_probability"][r, c]),
                    "arrival_hours": None if np.isinf(arr) else round(arr, 1)})
    return out
