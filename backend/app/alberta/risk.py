"""Community risk factors, risk score and warning tier for one day (or one what-if scenario).

No fire arrival time is used. Every factor is scaled 0-1 (1 = worse) and the score is
100 x sum(weight x factor), with the weights in config.yaml (alberta.risk_weights). The raw
values behind each factor are returned too, so the front end can explain a score
("active fire 8 km away", "1 road out", "nearest hospital 64 km").

Warning tiers (alberta.warnings):
  Evacuation Order  an active fire within order_fire_km
  Evacuation Alert  an active fire within alert_fire_km, or risk score >= alert_risk
  Advisory          risk score >= advisory_risk (optionally also Extreme fire danger / high EWFI
                    nearby, off by default so advisories follow the risk analysis)
"""
from __future__ import annotations

import math

import numpy as np

from ..config import get_config
from .area import fire_proximity

LEVELS = ["none", "advisory", "alert", "order"]
LEVEL_LABEL = {"order": "Evacuation Order", "alert": "Evacuation Alert", "advisory": "Advisory", "none": "No warning"}
FDR_NAMES = ["Low", "Moderate", "High", "Very High", "Extreme"]


def _window(a: np.ndarray, row: int, col: int, r: int):
    r0, r1 = max(row - r, 0), min(row + r + 1, a.shape[0])
    c0, c1 = max(col - r, 0), min(col + r + 1, a.shape[1])
    win = np.asarray(a[r0:r1, c0:c1], dtype=np.float32)
    yy, xx = np.mgrid[r0:r1, c0:c1]
    return win[(yy - row) ** 2 + (xx - col) ** 2 <= r * r]


def _stat(fn, v, default=0.0):
    v = v[np.isfinite(v)]
    return float(fn(v)) if v.size else default


def assess(communities: list[dict], day: dict, static: dict, cell_m: float,
           fire_names: dict | None = None) -> list[dict]:
    """day: arrays 'ewfi', 'fdr', 'burn_prob', 'fire_dist_km' (inf = no active fire),
    'hazard', 'risk' (area grids), optional 'fire_id' (nearest active fire per cell)."""
    cfg = get_config()["alberta"]
    w, wc = cfg["risk_weights"], cfg["warnings"]
    km = lambda k: max(1, int(round(k * 1000 / cell_m)))  # noqa: E731
    fuel = static["flammability"] * static["density"]
    max_pop = math.log10(1_300_000)
    near = km(wc["search_radius_km"])
    out = []
    for c in communities:
        r, col = c["row"], c["col"]
        fire_km = float(np.asarray(day["fire_dist_km"][r, col], dtype=np.float32))
        if not math.isfinite(fire_km):
            fire_km = math.inf
        ewfi_near = _stat(np.max, _window(day["ewfi"], r, col, near))
        fdr_near = _stat(np.max, _window(day["fdr"], r, col, near))
        ewfi10 = _stat(np.mean, _window(day["ewfi"], r, col, km(10)))
        fuel10 = _stat(np.mean, _window(fuel, r, col, km(10)))
        bp5 = _stat(np.max, _window(day["burn_prob"], r, col, km(5)))
        hazard5 = _stat(np.mean, _window(day["hazard"], r, col, km(5)))
        exits = int(c["road_exits"])
        factors = {
            "fire_proximity": float(fire_proximity(np.array([fire_km]))[0]),
            "fire_weather": min(1.0, ewfi10 / 30.0),
            "burn_likelihood": min(1.0, bp5),
            "fuel": min(1.0, fuel10),
            "exposure": min(1.0, math.log10(max(c["population"], 1)) / max_pop),
            "evacuation_difficulty": 1.0 if exits == 0 else 1.0 / exits,
            "medical_access": min(1.0, float(c["hospital_km"]) / 100.0),
        }
        score = 100 * sum(w[k] * factors[k] for k in w)
        raw = {
            "nearest_fire_km": round(fire_km, 1) if math.isfinite(fire_km) else None,
            "area_hazard_5km_mean": round(hazard5, 1),
            "ewfi_10km_mean": round(ewfi10, 2), "ewfi_near_max": round(ewfi_near, 2),
            "fire_danger_class": int(fdr_near), "fuel_10km_mean": round(fuel10, 3),
            "burn_likelihood_5km_max": round(bp5, 3), "population": int(c["population"]),
            "road_exits": exits, "hospital_km": round(float(c["hospital_km"]), 1),
        }

        if fire_km <= wc["order_fire_km"]:
            level = "order"
            reason = "Active fire at the community" if fire_km == 0 else f"Active fire {fire_km:.0f} km away"
        elif fire_km <= wc["alert_fire_km"]:
            level, reason = "alert", f"Active fire {fire_km:.0f} km away"
        elif score >= wc["alert_risk"]:
            level, reason = "alert", f"Risk score {score:.0f}"
        elif score >= wc["advisory_risk"]:
            level, reason = "advisory", f"Risk score {score:.0f}"
        elif ((wc.get("advisory_fdr") is not None and fdr_near >= wc["advisory_fdr"])
              or (wc.get("advisory_ewfi") is not None and ewfi_near >= wc["advisory_ewfi"])):
            level = "advisory"
            reason = f"Fire danger {FDR_NAMES[int(fdr_near)]}, EWFI {ewfi_near:.0f}"
        else:
            level, reason = "none", ""
        fire = None
        if fire_names is not None and "fire_id" in day and math.isfinite(fire_km):
            fire = fire_names.get(int(day["fire_id"][r, col]))
        top = sorted(factors, key=lambda k: -w[k] * factors[k])[:3]
        out.append({"community_id": c["id"], "risk_score": round(score, 1),
                    "factors": {k: round(v, 3) for k, v in factors.items()}, "top_factors": top, "raw": raw,
                    "warning_level": level, "warning_label": LEVEL_LABEL[level], "warning_reason": reason,
                    "nearest_fire_km": raw["nearest_fire_km"], "nearest_fire": fire})
    return out
