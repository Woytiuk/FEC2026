"""HTTP API for the Alberta outputs. Mounted at /ab by main.py.

Dates are YYYY-MM-DD inside the sim window (GET /ab/meta lists them).
"""
from __future__ import annotations

import itertools
import json
import math
import warnings as warnings_module
from collections import OrderedDict
from functools import lru_cache

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_config
from ..db import SessionLocal
from . import area, model, risk, tiles
from .grid import GridNotBuilt, get_grid
from .routes import RoutePlan
from .tables import AbCommunity, AbCommunityDay

router = APIRouter(prefix="/ab", tags=["alberta"])
LEVEL_RANK = {lvl: i for i, lvl in enumerate(risk.LEVELS)}


def get_session():
    with SessionLocal() as s:
        yield s


def grid():
    try:
        return get_grid()
    except GridNotBuilt as e:
        raise HTTPException(409, str(e))


def check_date(date: str) -> str:
    g = grid()
    if date not in g.dates:
        raise HTTPException(422, f"date must be within {g.dates[0]}..{g.dates[-1]}")
    return date


@lru_cache
def communities_static() -> list[dict]:
    with SessionLocal() as s:
        return [{"id": c.id, "name": c.name, "kind": c.kind, "lat": c.lat, "lon": c.lon,
                 "population": c.population, "population_estimated": c.population_estimated,
                 "hospital_km": c.hospital_km, "nearest_hospital": c.nearest_hospital,
                 "road_exits": c.road_exits, "road_node": c.road_node, "row": c.row, "col": c.col}
                for c in s.query(AbCommunity).order_by(AbCommunity.id).all()]


def day_rows(session: Session, date: str) -> dict[int, AbCommunityDay]:
    return {r.community_id: r for r in session.query(AbCommunityDay).filter_by(date=date).all()}


def _feature(c: dict, d: dict) -> dict:
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(c["lon"], 5), round(c["lat"], 5)]},
            "properties": {k: c[k] for k in ("id", "name", "kind", "population", "population_estimated",
                                             "hospital_km", "nearest_hospital", "road_exits")} | d}


def _day_dict(r: AbCommunityDay) -> dict:
    return {"risk_score": r.risk_score, "warning_level": r.warning_level,
            "warning_label": risk.LEVEL_LABEL[r.warning_level], "warning_reason": r.warning_reason,
            "nearest_fire_km": r.nearest_fire_km, "nearest_fire": r.nearest_fire,
            "factors": r.factors["factors"], "top_factors": r.factors.get("top_factors", []), "raw": r.factors["raw"]}


# ---------------------------------------------------------------- scenarios (what-if ignitions)
SCENARIOS: "OrderedDict[str, dict]" = OrderedDict()
_ids = itertools.count(1)


class NewFire(BaseModel):
    lat: float = Field(..., ge=48.9, le=60.1)
    lon: float = Field(..., ge=-120.1, le=-109.9)
    radius_km: float = Field(1.0, gt=0, le=50, description="size of the hypothetical fire")


class ScenarioRequest(BaseModel):
    date: str = Field(..., description="weather day from the sim window, YYYY-MM-DD")
    weather_scale: float = Field(1.0, gt=0, le=3, description="multiply FWI, ISI and BUI, e.g. 1.3 for a hotter, drier, windier day")
    new_fires: list[NewFire] = Field(default_factory=list, description="hypothetical fires added to that day's active fires")


# ---------------------------------------------------------------- routing plans (cached)
@lru_cache(maxsize=8)
def day_plan(date: str) -> RoutePlan:
    g = grid()
    with SessionLocal() as s:
        rows = day_rows(s, date)
    return RoutePlan(g.layer("hazard", date), g.layer("fire_dist_km", date), communities_static(),
                     {i: r.warning_level for i, r in rows.items()}, {i: r.nearest_fire_km for i, r in rows.items()})


def scenario_plan(sid: str) -> RoutePlan:
    sc = SCENARIOS.get(sid)
    if sc is None:
        raise HTTPException(404, "scenario not found (scenarios are kept in memory; run /ab/scenario again)")
    if "plan" not in sc:
        by = {a["community_id"]: a for a in sc["assessments"]}
        sc["plan"] = RoutePlan(sc["hazard"], sc["fire_dist_km"], communities_static(),
                               {i: a["warning_level"] for i, a in by.items()},
                               {i: a["nearest_fire_km"] for i, a in by.items()})
    return sc["plan"]


# ---------------------------------------------------------------- routes
@router.get("/meta")
def meta():
    """Grid description, dates, layers and their legends, warning thresholds."""
    g = grid()
    cfg = get_config()["alberta"]
    return {"cell_m": g.meta["cell_m"], "cell_ha": g.meta["cell_m"] ** 2 / 10_000, "crs": g.crs,
            "shape": g.meta["shape"], "bounds": g.meta["bounds_latlon"], "dates": g.dates,
            "cells_in_alberta": g.meta["cells_in_alberta"], "blank_fdr_days": g.meta.get("blank_fdr_days", []),
            "layers": [tiles.legend(k) for k in tiles.LAYERS],
            "tile_url": "/ab/tiles/{layer}/{date}/{z}/{x}/{y}.png",
            "warnings": cfg["warnings"], "risk_weights": cfg["risk_weights"], "ewfi": cfg["ewfi"]}


@router.get("/tiles/{layer}/{date}/{z}/{x}/{y}.png")
def tile(layer: str, date: str, z: int, x: int, y: int):
    """PNG map tile. `date` is a sim day, `static` for static layers, or `scenario-<id>` for a
    what-if run (layers `risk`, `hazard`, `ewfi`, `burn_prob`)."""
    if layer not in tiles.LAYERS:
        raise HTTPException(404, f"unknown layer, expected one of {sorted(tiles.LAYERS)}")
    headers = {"Cache-Control": "public, max-age=3600"}
    if date.startswith("scenario-"):
        sc = SCENARIOS.get(date.removeprefix("scenario-"))
        if sc is None:
            raise HTTPException(404, "scenario not found")
        if layer not in sc["grids"]:
            raise HTTPException(422, f"scenario layers: {sorted(sc['grids'])}")
        return Response(tiles.render(sc["grids"][layer], layer, z, x, y), media_type="image/png", headers=headers)
    if not tiles.LAYERS[layer].get("static"):
        check_date(date)
    else:
        grid()
    return Response(tiles.day_tile(layer, date, z, x, y), media_type="image/png", headers=headers)


@router.get("/cell")
def cell(lat: float, lon: float, date: str):
    """Every value at one 1 km cell (for a click popup)."""
    g = grid()
    i = g.day_index(check_date(date))
    r, c = (int(v) for v in g.latlon_to_rc(lat, lon))
    if not g.inside(r, c) or not g.mask[r, c]:
        raise HTTPException(404, "point is outside Alberta")

    def val(a):
        v = float(a[r, c])
        return None if not math.isfinite(v) else round(v, 3)

    out = {"row": r, "col": c, "date": date}
    for k in ("ewfi", "fwi", "isi", "bui", "ffmc", "fdr"):
        out[k] = val(g.daily(k)[i])
    out["burn_likelihood"] = val(g.daily("burn_prob")[i])
    out["area_hazard"] = val(g.daily("hazard")[i])
    out["area_risk"] = val(g.daily("risk")[i])
    out["nearest_fire_km"] = val(g.daily("fire_dist_km")[i])
    for k in ("flammability", "density", "water_prox", "water_dist_m", "exposure", "since_burn", "since_harvest"):
        out[k] = val(g.static[k])
    out["fuel_mix"] = {code: round(float(g.static[f"fuel_frac_{code}"][r, c]), 2)
                       for code in (k.removeprefix("fuel_frac_") for k in g.static if k.startswith("fuel_frac_"))
                       if g.static[f"fuel_frac_{code}"][r, c] > 0.01}
    return out


@router.get("/communities")
def communities(date: str, min_level: str = Query("none", pattern="^(none|advisory|alert|order)$"),
                min_risk: float = 0, session: Session = Depends(get_session)):
    """GeoJSON points: every community with its risk score, factors and warning for the day."""
    check_date(date)
    rows = day_rows(session, date)
    feats = [_feature(c, _day_dict(rows[c["id"]])) for c in communities_static()
             if LEVEL_RANK[rows[c["id"]].warning_level] >= LEVEL_RANK[min_level] and rows[c["id"]].risk_score >= min_risk]
    return {"type": "FeatureCollection", "date": date, "features": feats}


@router.get("/communities/{community_id}")
def community(community_id: int, date: str | None = None, session: Session = Depends(get_session)):
    """One community: static facts, the day's factors, and the 30-day timeline of score and warning."""
    c = next((c for c in communities_static() if c["id"] == community_id), None)
    if c is None:
        raise HTTPException(404, "community not found")
    rows = session.query(AbCommunityDay).filter_by(community_id=community_id).order_by(AbCommunityDay.date).all()
    out = {k: v for k, v in c.items() if k not in ("row", "col", "road_node")}
    out["timeline"] = [{"date": r.date, "risk_score": r.risk_score, "warning_level": r.warning_level,
                        "nearest_fire_km": r.nearest_fire_km} for r in rows]
    if date:
        check_date(date)
        r = next(r for r in rows if r.date == date)
        out["day"] = {"date": date, **_day_dict(r)}
    return out


@router.get("/warnings")
def warnings(date: str, min_level: str = Query("alert", pattern="^(advisory|alert|order)$"),
             session: Session = Depends(get_session)):
    """Warnings for the day, most urgent first (Order, then Alert, then Advisory; then highest risk)."""
    check_date(date)
    rows = day_rows(session, date)
    out = []
    for c in communities_static():
        r = rows[c["id"]]
        if LEVEL_RANK[r.warning_level] >= LEVEL_RANK[min_level]:
            out.append({"community_id": c["id"], "community": c["name"], "kind": c["kind"], "lat": c["lat"],
                        "lon": c["lon"], "population": c["population"], "road_exits": c["road_exits"],
                        **_day_dict(r)})
    out.sort(key=lambda w: (-LEVEL_RANK[w["warning_level"]], -w["risk_score"]))
    counts = {lvl: sum(r.warning_level == lvl for r in rows.values()) for lvl in risk.LEVELS}
    return {"date": date, "counts": counts, "warnings": out}


@router.get("/routes/{community_id}")
def routes(community_id: int, date: str | None = None, scenario_id: str | None = None,
           alternatives: int = Query(1, ge=0, le=3)):
    """Escape routes (GeoJSON LineStrings) from a community to the nearest safe towns with a hospital."""
    if scenario_id:
        plan = scenario_plan(scenario_id)
    elif date:
        plan = day_plan(check_date(date))
    else:
        raise HTTPException(422, "give date or scenario_id")
    try:
        return plan.route(community_id, alternatives)
    except KeyError:
        raise HTTPException(404, "community not found")


@router.get("/fires")
def fires(date: str | None = None):
    """2024 NBAC fire perimeters in Alberta (final season perimeters). With date: only fires
    burning that day."""
    g = grid()
    fc = json.loads((g.dir / "fires.geojson").read_text())
    if date:
        check_date(date)
        fc["features"] = [f for f in fc["features"] if f["properties"]["start"] <= date <= f["properties"]["end"]]
    fc["note"] = "Final 2024 perimeters (NBAC), not the size on the day."
    return fc


@router.get("/hospitals")
def hospitals(date: str | None = None):
    """Alberta hospitals. With `date`, each one also gets `nearest_fire_km` and a `status`:
    `closed` when an active fire is within warnings.order_fire_km (the red Evacuation Order zone
    on the risk map), otherwise `open`."""
    g = grid()
    rows = json.loads((g.dir / "hospitals.json").read_text())
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]},
              "properties": {"name": h["name"], "type": h["facility_type"]}} for h in rows]
    if date is not None and rows:
        fire_dist = g.daily("fire_dist_km")[g.day_index(check_date(date))]
        closed_km = get_config()["alberta"]["warnings"]["order_fire_km"]
        rr, cc = g.latlon_to_rc(np.array([h["lat"] for h in rows]), np.array([h["lon"] for h in rows]))
        for f, r, c in zip(feats, np.asarray(rr, int), np.asarray(cc, int)):
            km = float(fire_dist[r, c]) if g.inside(r, c) else math.inf
            km = round(km, 1) if math.isfinite(km) else None
            f["properties"]["nearest_fire_km"] = km
            f["properties"]["status"] = "closed" if km is not None and km <= closed_km else "open"
    return {"type": "FeatureCollection", "features": feats}


@router.get("/model")
def model_info():
    """Burn-likelihood model: features, coefficients and spatial cross-validation AUC."""
    return json.loads((grid().dir / "model.json").read_text())


@router.get("/areas/summary")
def areas_summary(date: str, top: int = Query(20, ge=1, le=200)):
    """Province-wide area risk for the day: share of Alberta in each risk band, and the
    highest-risk 10 km x 10 km blocks (with the communities in them)."""
    g = grid()
    check_date(date)
    rk = g.layer("risk", date)
    hz = g.layer("hazard", date)
    v = rk[g.mask & np.isfinite(rk)]
    bands = [(0, 15, "low"), (15, 30, "moderate"), (30, 45, "high"), (45, 60, "very_high"), (60, 101, "extreme")]
    out = {"date": date, "cells": int(v.size),
           "bands": [{"band": n, "min": lo, "max": hi, "share": round(float(((v >= lo) & (v < hi)).mean()), 4)}
                     for lo, hi, n in bands],
           "mean_risk": round(float(v.mean()), 1), "mean_hazard": round(float(np.nanmean(hz[g.mask])), 1)}
    b = int(round(10_000 / g.meta["cell_m"]))
    R, C = (g.rows // b) * b, (g.cols // b) * b
    with warnings_module.catch_warnings():  # blocks fully outside Alberta are all-NaN
        warnings_module.simplefilter("ignore", RuntimeWarning)
        blocks = np.nanmean(rk[:R, :C].reshape(R // b, b, C // b, b), axis=(1, 3))
    order = np.argsort(np.nan_to_num(blocks, nan=-1).ravel())[::-1][:top]
    comms = communities_static()
    items = []
    for k in order:
        br, bc = divmod(int(k), C // b)
        lat, lon = g.rc_to_latlon(br * b + b / 2, bc * b + b / 2)
        inside = [c["name"] for c in comms if br * b <= c["row"] < (br + 1) * b and bc * b <= c["col"] < (bc + 1) * b]
        items.append({"lat": round(float(lat), 4), "lon": round(float(lon), 4), "mean_risk": round(float(blocks.flat[k]), 1),
                      "communities": inside[:10]})
    out["top_blocks_10km"] = items
    return out


@router.post("/scenario")
def scenario(req: ScenarioRequest):
    """What-if on area risk: take a sim day, scale its fire weather and/or add hypothetical
    fires, then recompute EWFI, burn likelihood, area hazard and risk, community scores and
    warnings. Returns tile URLs and a scenario_id for routes."""
    g = grid()
    i = g.day_index(check_date(req.date))
    s = req.weather_scale
    cfg = get_config()["alberta"]
    st = g.static
    fwi = np.asarray(g.daily("fwi")[i], dtype=np.float32) * s
    ewfi = np.maximum(fwi * st["flammability"] * st["density"] - cfg["ewfi"]["water_penalty"] * st["water_prox"],
                      cfg["ewfi"]["floor"]).astype(np.float32)
    day = {"ewfi": ewfi, "isi": np.asarray(g.daily("isi")[i], np.float32) * s,
           "bui": np.asarray(g.daily("bui")[i], np.float32) * s, "fwi": fwi}
    m = json.loads((g.dir / "model.json").read_text())
    bp = model.predict(m, st, day, g.mask)
    fire_dist = np.asarray(g.daily("fire_dist_km")[i], dtype=np.float32)
    if req.new_fires:
        yy, xx = np.mgrid[0:g.rows, 0:g.cols]
        cell_km = g.meta["cell_m"] / 1000
        for f in req.new_fires:
            r, c = (int(v) for v in g.latlon_to_rc(f.lat, f.lon))
            d = np.maximum(np.hypot(yy - r, xx - c) * cell_km - f.radius_km, 0).astype(np.float32)
            fire_dist = np.minimum(fire_dist, d)
    hz = area.hazard(ewfi, bp, st, fire_dist, g.mask)
    rk = area.risk(hz, st["exposure"], fire_dist)
    assessed = risk.assess(communities_static(), {"ewfi": ewfi, "fdr": g.daily("fdr")[i], "burn_prob": bp,
                                                  "fire_dist_km": fire_dist, "hazard": hz, "risk": rk},
                           st, g.meta["cell_m"])
    sid = str(next(_ids))
    SCENARIOS[sid] = {"grids": {"risk": rk, "hazard": hz, "ewfi": ewfi, "burn_prob": bp},
                      "hazard": hz, "fire_dist_km": fire_dist, "assessments": assessed, "request": req.model_dump()}
    while len(SCENARIOS) > 20:
        SCENARIOS.popitem(last=False)

    with SessionLocal() as sess:
        base = day_rows(sess, req.date)
    by = {c["id"]: c for c in communities_static()}
    changed = []
    for a in assessed:
        b0 = base[a["community_id"]]
        if a["warning_level"] != "none" or a["risk_score"] - b0.risk_score >= 5:
            c = by[a["community_id"]]
            changed.append({"community_id": c["id"], "community": c["name"], "lat": c["lat"], "lon": c["lon"],
                            "population": c["population"], "risk_score": a["risk_score"],
                            "baseline_risk_score": b0.risk_score, "warning_level": a["warning_level"],
                            "baseline_warning_level": b0.warning_level, "warning_label": a["warning_label"],
                            "warning_reason": a["warning_reason"], "top_factors": a["top_factors"],
                            "factors": a["factors"], "raw": a["raw"]})
    changed.sort(key=lambda x: (-LEVEL_RANK[x["warning_level"]], -x["risk_score"]))
    counts = {lvl: sum(a["warning_level"] == lvl for a in assessed) for lvl in risk.LEVELS}
    v = rk[g.mask & np.isfinite(rk)]
    return {
        "scenario_id": sid, "request": req.model_dump(), "warning_counts": counts,
        "baseline_warning_counts": {lvl: sum(r.warning_level == lvl for r in base.values()) for lvl in risk.LEVELS},
        "mean_area_risk": round(float(v.mean()), 1),
        "tile_urls": {k: f"/ab/tiles/{k}/scenario-{sid}/{{z}}/{{x}}/{{y}}.png" for k in SCENARIOS[sid]["grids"]},
        "communities": changed,
    }
