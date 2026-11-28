"""Area risk for every 1 km cell (no fire arrival time).

    hazard (0-100) = 100 x weighted sum of
        fire_weather     EWFI / 30, capped at 1
        burn_likelihood  model output (model.py)
        fuel             flammability x density
        fire_proximity   1 at an active fire, falling to 0 at `fire_proximity_km`
    exposure (0-1)  = what is there to lose: people within 10 km (log scale) and hospitals within 10 km
    risk (0-100)    = hazard x (base + (1 - base) x exposure)

`base` keeps remote, empty forest visible on the map (it can still burn) while ranking places
with people and services higher. Weights are in config.yaml (alberta.area).
"""
from __future__ import annotations

import math

import numpy as np
from scipy.signal import fftconvolve

from ..config import get_config


def _disk(radius_cells: int) -> np.ndarray:
    y, x = np.mgrid[-radius_cells:radius_cells + 1, -radius_cells:radius_cells + 1]
    return (x * x + y * y <= radius_cells * radius_cells).astype(np.float32)


def exposure_grid(shape, cell_m: float, communities: list[tuple[int, int, int]],
                  hospitals: list[tuple[int, int]]) -> np.ndarray:
    """communities: (row, col, population); hospitals: (row, col)."""
    cfg = get_config()["alberta"]["area"]
    k = _disk(max(1, int(round(cfg["exposure_radius_km"] * 1000 / cell_m))))
    pop = np.zeros(shape, np.float32)
    for r, c, p in communities:
        if 0 <= r < shape[0] and 0 <= c < shape[1]:
            pop[r, c] += p
    hosp = np.zeros(shape, np.float32)
    for r, c in hospitals:
        if 0 <= r < shape[0] and 0 <= c < shape[1]:
            hosp[r, c] += 1
    pop_near = np.maximum(fftconvolve(pop, k, mode="same"), 0)
    hosp_near = np.maximum(fftconvolve(hosp, k, mode="same"), 0)
    people = np.log10(1 + pop_near) / math.log10(1 + cfg["exposure_pop_max"])
    services = np.minimum(hosp_near, cfg["exposure_hospitals_max"]) / cfg["exposure_hospitals_max"]
    w = cfg["exposure_weights"]
    return np.clip(w["people"] * people + w["hospitals"] * services, 0, 1).astype(np.float32)


def fire_proximity(fire_dist_km: np.ndarray) -> np.ndarray:
    km = get_config()["alberta"]["area"]["fire_proximity_km"]
    d = np.nan_to_num(np.asarray(fire_dist_km, dtype=np.float32), nan=np.inf, posinf=np.inf)
    return np.clip(1 - d / km, 0, 1).astype(np.float32)


def hazard_components(ewfi, burn_prob, static: dict, fire_dist_km) -> dict:
    return {
        "fire_weather": np.clip(np.nan_to_num(np.asarray(ewfi, np.float32)) / 30.0, 0, 1),
        "burn_likelihood": np.clip(np.nan_to_num(np.asarray(burn_prob, np.float32)), 0, 1),
        "fuel": np.clip(np.nan_to_num(static["flammability"] * static["density"]), 0, 1),
        "fire_proximity": fire_proximity(fire_dist_km),
    }


def hazard(ewfi, burn_prob, static: dict, fire_dist_km, mask) -> np.ndarray:
    w = get_config()["alberta"]["area"]["hazard_weights"]
    comp = hazard_components(ewfi, burn_prob, static, fire_dist_km)
    h = 100 * sum(w[k] * comp[k] for k in w)
    h = h.astype(np.float32)
    h[~mask] = np.nan
    return h


def risk(hazard_grid: np.ndarray, exposure: np.ndarray) -> np.ndarray:
    base = get_config()["alberta"]["area"]["exposure_base"]
    return (hazard_grid * (base + (1 - base) * exposure)).astype(np.float32)
