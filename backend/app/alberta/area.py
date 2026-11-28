"""Area risk for every 1 km cell (no fire arrival time).

    hazard (0-100) = 100 x weighted sum of
        fire_weather     EWFI / 30, capped at 1
        burn_likelihood  model output (model.py)
        fuel             flammability x density
        fire_proximity   exp(-distance / fire_decay_km) to the nearest active fire, 0 past
                         fire_proximity_km, so nearby fires count far more than distant ones
    exposure (0-1)  = what is there to lose: people and hospitals nearby, weighted ~exp(-km / 8)
    The hazard is then smoothed (Gaussian, smooth_km) so neighbouring cells blend.
    risk (0-100)    = max(hazard x (base + (1 - base) x exposure), warning floor near active fires)
                      The colours follow the warning tiers: 35 Advisory yellow, 60 Alert orange,
                      80+ Order red (fire within 5 km), matching the front end's warning colours.

`base` keeps remote, empty forest visible on the map (it can still burn) while ranking places
with people and services higher. Weights are in config.yaml (alberta.area).
"""
from __future__ import annotations

import math

import numpy as np
from scipy.signal import fftconvolve

from ..config import get_config


def _falloff_kernel(decay_cells: float) -> np.ndarray:
    """Circular exp(-r / decay) kernel that eases to exactly 0 at 4 x decay: 1 at the centre,
    fading smoothly with no edge (a truncated kernel leaves a visible square/circle)."""
    r = max(1, int(math.ceil(4 * decay_cells)))
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    floor = math.exp(-4.0)
    k = (np.exp(-np.hypot(x, y) / decay_cells) - floor) / (1 - floor)
    return np.clip(k, 0, None).astype(np.float32)


def smooth(a: np.ndarray, mask: np.ndarray, sigma_cells: float) -> np.ndarray:
    """Gaussian smoothing that ignores cells outside the mask / without data, so
    neighbouring 1 km cells blend instead of jumping from one colour to another."""
    if sigma_cells <= 0:
        return a
    r = max(1, int(math.ceil(3 * sigma_cells)))
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    k = np.exp(-(x * x + y * y) / (2 * sigma_cells ** 2)).astype(np.float32)
    ok = mask & np.isfinite(a)
    num = fftconvolve(np.where(ok, a, 0).astype(np.float32), k, mode="same")
    den = fftconvolve(ok.astype(np.float32), k, mode="same")
    out = np.where(den > 1e-6, num / np.maximum(den, 1e-6), np.nan).astype(np.float32)
    out[~mask] = np.nan
    return out


def exposure_grid(shape, cell_m: float, communities: list[tuple[int, int, int]],
                  hospitals: list[tuple[int, int]]) -> np.ndarray:
    """communities: (row, col, population); hospitals: (row, col)."""
    cfg = get_config()["alberta"]["area"]
    k = _falloff_kernel(cfg["exposure_decay_km"] * 1000 / cell_m)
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
    # Saturating curve (0 with nobody, 0.5 at exposure_half_pop, -> 1 for big cities). Unlike a log
    # scale it rises gently from 0, so a town's influence fades out without a visible ring.
    people = pop_near / (pop_near + cfg["exposure_half_pop"])
    services = np.minimum(hosp_near, cfg["exposure_hospitals_max"]) / cfg["exposure_hospitals_max"]
    w = cfg["exposure_weights"]
    return np.clip(w["people"] * people + w["hospitals"] * services, 0, 1).astype(np.float32)


def fire_proximity(fire_dist_km: np.ndarray) -> np.ndarray:
    """1 at an active fire, decaying exponentially with distance (nearby fires weigh far more
    than distant ones), easing to exactly 0 at fire_proximity_km (no step at the cutoff)."""
    cfg = get_config()["alberta"]["area"]
    d = np.nan_to_num(np.asarray(fire_dist_km, dtype=np.float32), nan=np.inf, posinf=np.inf)
    floor = math.exp(-cfg["fire_proximity_km"] / cfg["fire_decay_km"])
    p = (np.exp(-np.maximum(d, 0) / cfg["fire_decay_km"]) - floor) / (1 - floor)
    return np.clip(p, 0, 1).astype(np.float32)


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
    h = (100 * sum(w[k] * comp[k] for k in w)).astype(np.float32)
    h[~mask] = np.nan
    cell_km = get_config()["alberta"]["cell_m"] / 1000
    return smooth(h, mask, get_config()["alberta"]["area"]["smooth_km"] / cell_km)


def warning_floor(fire_dist_km: np.ndarray) -> np.ndarray:
    """Minimum risk a cell gets from active fires, lined up with the community warning tiers so
    the map colours match the front end's warning colours:
      within order_fire_km (5)  -> 80-100  red, like an Evacuation Order
      within alert_fire_km (20) -> 60-80   orange, like an Evacuation Alert
      then fading 60 -> 0 over `fade_km` beyond that, through Advisory yellow (35)
    Each band grades with distance, so red steps to orange to yellow to green."""
    w = get_config()["alberta"]["warnings"]
    fade = get_config()["alberta"]["area"]["warning_fade_km"]
    o, a = w["order_fire_km"], w["alert_fire_km"]
    d = np.nan_to_num(np.asarray(fire_dist_km, dtype=np.float32), nan=np.inf, posinf=np.inf)
    out = np.zeros(d.shape, np.float32)
    out = np.where(d <= o, 100 - 20 * d / o, out)
    out = np.where((d > o) & (d <= a), 80 - 20 * (d - o) / (a - o), out)
    out = np.where((d > a) & (d <= a + fade), 60 * (1 - (d - a) / fade), out)
    return out.astype(np.float32)


def risk(hazard_grid: np.ndarray, exposure: np.ndarray, fire_dist_km: np.ndarray | None = None) -> np.ndarray:
    """hazard x exposure, raised to the warning floor near active fires (see warning_floor)."""
    base = get_config()["alberta"]["area"]["exposure_base"]
    r = (hazard_grid * (base + (1 - base) * exposure)).astype(np.float32)
    if fire_dist_km is not None:
        r = np.where(np.isfinite(r), np.maximum(r, warning_floor(fire_dist_km)), r)
    return r.astype(np.float32)
