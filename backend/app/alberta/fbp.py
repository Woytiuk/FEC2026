"""Canadian Forest Fire Behaviour Prediction (FBP) System, the parts we need.

Equations and constants are from Forestry Canada (1992) ST-X-3 "Development and structure
of the Canadian Forest Fire Behavior Prediction System", with the Wotton et al. (2009)
updates. NRCan's fuel type descriptions:
https://natural-resources.canada.ca/forests-forestry/wildland-fires/canada-fire-behaviour-prediction-system-fuel-types

Simplifications (stated so judges can see them):
* No slope effect (no elevation data in the sim package) and no wind direction (CWFIS gives
  ISI, which already includes wind speed, but not direction), so spread is the same in every
  direction (head-fire rate of spread used everywhere).
* Foliar moisture content is a fixed summer value (config), not computed from date and latitude.
* Summer conditions: aspen is treated as green (D-2 = 0.2 x D-1) and mixedwood as M-2.

Flammability (Samuel's choice, option A) = head fire intensity HFI = 300 x TFC x ROS (kW/m)
at reference weather, divided by the highest HFI among Alberta fuel types, so 0-1.
"""
from __future__ import annotations

import math

import numpy as np

# Rate of spread curve RSI = a * (1 - exp(-b * ISI)) ** c   (m/min)
ROS_ABC = {
    "C-1": (90, 0.0649, 4.5), "C-2": (110, 0.0282, 1.5), "C-3": (110, 0.0444, 3.0),
    "C-4": (110, 0.0293, 1.5), "C-5": (30, 0.0697, 4.0), "C-6": (30, 0.0800, 3.0),
    "C-7": (45, 0.0305, 2.0), "D-1": (30, 0.0232, 1.6), "O-1a": (190, 0.0310, 1.4),
}
# Buildup effect BE = exp(50 * ln(q) * (1/BUI - 1/BUI0))
BUI_Q = {"C-1": (0.90, 72), "C-2": (0.70, 64), "C-3": (0.75, 62), "C-4": (0.80, 66),
         "C-5": (0.80, 56), "C-6": (0.80, 62), "C-7": (0.85, 106), "D-1": (0.90, 32),
         "M-2": (0.80, 50), "O-1a": (1.0, 1)}
# Crown base height (m) and crown fuel load (kg/m2)
CBH = {"C-1": 2, "C-2": 3, "C-3": 8, "C-4": 4, "C-5": 18, "C-6": 7, "C-7": 10, "M-2": 6}
CFL = {"C-1": 0.75, "C-2": 0.8, "C-3": 1.15, "C-4": 1.2, "C-5": 1.2, "C-6": 1.8, "C-7": 0.5, "M-2": 0.8}

# Raster codes in the CWFIS 2026 FBP fuel map (see static/fuels/fuel_type_legend.csv) ->
# (FBP fuel type used in summer, percent conifer for mixedwood)
FUEL_CODES = {
    1: ("C-1", None), 2: ("C-2", None), 3: ("C-3", None), 4: ("C-4", None), 5: ("C-5", None),
    6: ("C-6", None), 7: ("C-7", None),
    11: ("D-2", None),   # mapped as leafless aspen; green in July/August
    13: ("D-2", None),   # D-1/D-2 aspen
    31: ("O-1a", None),
    625: ("M-2", 25), 650: ("M-2", 50), 675: ("M-2", 75),
}
NON_FUEL_CODES = {0, 101, 102, 105, 65535}
WATER_CODE = 102


def _be(fuel: str, bui):
    q, bui0 = BUI_Q[fuel]
    if q == 1.0:
        return np.ones_like(np.asarray(bui, dtype=float))
    bui = np.maximum(np.asarray(bui, dtype=float), 1e-3)
    return np.exp(50.0 * math.log(q) * (1.0 / bui - 1.0 / bui0))


def _rsi(fuel: str, isi):
    a, b, c = ROS_ABC[fuel]
    return a * (1.0 - np.exp(-b * np.asarray(isi, dtype=float))) ** c


def curing_factor(curing_pct: float) -> float:
    c = curing_pct
    return 0.005 * (math.exp(0.061 * c) - 1) if c < 58.8 else 0.176 + 0.02 * (c - 58.8)


def ros(fuel: str, isi, bui, pc: float | None = None, curing_pct: float = 70.0):
    """Head fire rate of spread (m/min) for a summer fuel type."""
    if fuel == "D-2":
        return 0.2 * _rsi("D-1", isi) * _be("D-1", bui)
    if fuel == "M-2":
        p = (pc or 50) / 100.0
        return (p * _rsi("C-2", isi) + (1 - p) * 0.2 * _rsi("D-1", isi)) * _be("M-2", bui)
    if fuel == "O-1a":
        return _rsi("O-1a", isi) * curing_factor(curing_pct)
    return _rsi(fuel, isi) * _be(fuel, bui)


def sfc(fuel: str, bui, ffmc, pc: float | None = None, grass_load: float = 0.35):
    """Surface fuel consumption (kg/m2)."""
    bui = np.asarray(bui, dtype=float)
    ffmc = np.asarray(ffmc, dtype=float)
    if fuel == "C-1":
        d = ffmc - 84
        return np.where(d > 0, 0.75 + 0.75 * np.sqrt(1 - np.exp(-0.23 * np.maximum(d, 0))),
                        0.75 - 0.75 * np.sqrt(1 - np.exp(0.23 * np.minimum(d, 0))))
    if fuel == "C-2":
        return 5.0 * (1 - np.exp(-0.0115 * bui))
    if fuel in ("C-3", "C-4"):
        return 5.0 * (1 - np.exp(-0.0164 * bui)) ** 2.24
    if fuel in ("C-5", "C-6"):
        return 5.0 * (1 - np.exp(-0.0149 * bui)) ** 2.48
    if fuel == "C-7":
        ffc = np.where(ffmc > 70, 2.0 * (1 - np.exp(-0.104 * (ffmc - 70))), 0.0)
        return ffc + 1.5 * (1 - np.exp(-0.0201 * bui))
    if fuel in ("D-1", "D-2"):
        return 1.5 * (1 - np.exp(-0.0183 * bui))
    if fuel == "M-2":
        p = (pc or 50) / 100.0
        return p * sfc("C-2", bui, ffmc) + (1 - p) * sfc("D-1", bui, ffmc)
    if fuel == "O-1a":
        return np.full_like(bui, grass_load)
    raise KeyError(fuel)


def hfi(fuel: str, isi, bui, ffmc, pc: float | None = None, fmc: float = 110.0,
        curing_pct: float = 70.0):
    """Head fire intensity (kW/m), including crown fuel burned when the fire crowns."""
    r = ros(fuel, isi, bui, pc, curing_pct)
    s = sfc(fuel, bui, ffmc, pc)
    tfc = s
    if fuel in CBH:
        csi = 0.001 * CBH[fuel] ** 1.5 * (460 + 25.9 * fmc) ** 1.5
        rso = csi / (300 * np.maximum(s, 1e-6))
        cfb = np.where(r > rso, 1 - np.exp(-0.23 * (r - rso)), 0.0)
        cfl = CFL[fuel] if fuel != "M-2" else CFL["M-2"] * (pc or 50) / 100.0
        tfc = s + cfl * cfb
    return 300.0 * tfc * r


def flammability_table(ref: dict, fmc: float, curing_pct: float) -> dict[int, float]:
    """0-1 flammability per raster code: HFI at reference weather / max HFI."""
    vals = {code: float(hfi(f, ref["isi"], ref["bui"], ref["ffmc"], pc, fmc, curing_pct))
            for code, (f, pc) in FUEL_CODES.items()}
    top = max(vals.values())
    return {code: round(v / top, 4) for code, v in vals.items()}
