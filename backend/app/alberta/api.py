"""HTTP API for the Alberta outputs. Mounted at /ab by main.py.

Dates are YYYY-MM-DD inside the sim window (GET /ab/meta lists them).
"""
from __future__ import annotations

import itertools
import json
import math
from collections import OrderedDict
from functools import lru_cache

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_config
from ..db import SessionLocal
from . import risk, spread, tiles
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
            "arrival_hours": r.arrival_hours, "nearest_fire": r.nearest_fire,
            "factors": r.factors["factors"], "raw": r.factors["raw"]}


# ---------------------------------------------------------------- scenarios (what-if ignitions)
SCENARIOS: "OrderedDict[str, dict]" = OrderedDict()
_ids = itertools.count(1)


class SimulateRequest(BaseModel):
    lat: float = Field(..., ge=48.9, le=60.1)
    lon: float = Field(..., ge=-120.1, le=-109.9)
    date: str = Field(..., description="weather day from the sim window, YYYY-MM-DD")
    horizon_hours: float = Field(72, gt=0, le=240)
    weather_scale: float = Field(1.0, gt=0, le=3, description="multiply ISI/BUI/FWI, e.g. 1.2 for a hotter, windier day")


# ---------------------------------------------------------------- routing plans (cached)
@lru_cache(maxsize=8)
def day_plan(date: str) -> RoutePlan:
    with SessionLocal() as s:
        rows = day_rows(s, date)
    comms = [c | {"arrival_hours": rows[c["id"]].arrival_hours} for c in communities_static()]
    return RoutePlan(grid().layer("arrival", date), comms, {i: r.warning_level for i, r in rows.items()})


def scenario_plan(sid: str) -> RoutePlan:
    sc = SCENARIOS.get(sid)
    if sc is None:
        raise HTTPException(404, "scenario not found (scenarios are kept in memory; run /ab/simulate again)")
    if "plan" not in sc:
        by = {a["community_id"]: a for a in sc["assessments"]}
        comms = [c | {"arrival_hours": by[c["id"]]["arrival_hours"]} for c in communities_static()]
        sc["plan"] = RoutePlan(sc["arrival"], comms, {i: a["warning_level"] for i, a in by.items()})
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
    what-if run (layer `arrival`)."""
    if layer not in tiles.LAYERS:
        raise HTTPException(404, f"unknown layer, expected one of {sorted(tiles.LAYERS)}")
    headers = {"Cache-Control": "public, max-age=3600"}
    if date.startswith("scenario-"):
        sc = SCENARIOS.get(date.removeprefix("scenario-"))
        if sc is None:
            raise HTTPException(404, "scenario not found")
        if layer != "arrival":
            raise HTTPException(422, "scenarios only have the arrival layer")
        return Response(tiles.render(sc["arrival"], layer, z, x, y), media_type="image/png", headers=headers)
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
    out["arrival_hours"] = val(g.daily("arrival")[i])
    out["burn_likelihood"] = val(g.daily("burn_prob")[i])
    for k in ("flammability", "density", "water_prox", "water_dist_m", "since_burn", "since_harvest"):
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
                        "arrival_hours": r.arrival_hours} for r in rows]
    if date:
        check_date(date)
        r = next(r for r in rows if r.date == date)
        out["day"] = {"date": date, **_day_dict(r)}
    return out


@router.get("/warnings")
def warnings(date: str, min_level: str = Query("alert", pattern="^(advisory|alert|order)$"),
             session: Session = Depends(get_session)):
    """Warnings for the day, most urgent first (Order, then Alert, then Advisory; soonest fire first)."""
    check_date(date)
    rows = day_rows(session, date)
    out = []
    for c in communities_static():
        r = rows[c["id"]]
        if LEVEL_RANK[r.warning_level] >= LEVEL_RANK[min_level]:
            out.append({"community_id": c["id"], "community": c["name"], "kind": c["kind"], "lat": c["lat"],
                        "lon": c["lon"], "population": c["population"], "road_exits": c["road_exits"],
                        **_day_dict(r)})
    out.sort(key=lambda w: (-LEVEL_RANK[w["warning_level"]],
                            w["arrival_hours"] if w["arrival_hours"] is not None else 1e9, -w["risk_score"]))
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
def hospitals():
    g = grid()
    rows = json.loads((g.dir / "hospitals.json").read_text())
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]},
         "properties": {"name": h["name"], "type": h["facility_type"]}} for h in rows]}


@router.get("/model")
def model_info():
    """Burn-likelihood model: features, coefficients and spatial cross-validation AUC."""
    return json.loads((grid().dir / "model.json").read_text())


@router.post("/simulate")
def simulate(req: SimulateRequest):
    """What-if: a fire starts at (lat, lon) under a sim day's weather. Returns fire arrival
    (as tiles), the communities it threatens with warning tiers, and a scenario_id for routes."""
    g = grid()
    i = g.day_index(check_date(req.date))
    r, c = (int(v) for v in g.latlon_to_rc(req.lat, req.lon))
    if not g.inside(r, c) or not g.mask[r, c]:
        raise HTTPException(422, "ignition is outside Alberta")
    s = req.weather_scale
    day = {k: np.asarray(g.daily(k)[i], dtype=np.float32) for k in ("isi", "bui", "ffmc", "ewfi", "fdr")}
    ros = spread.ros_grid(g.static, day["isi"] * s, day["bui"] * s, day["ffmc"])
    src = np.zeros(g.mask.shape, bool)
    src[max(r - 1, 0):r + 2, max(c - 1, 0):c + 2] = True
    arrival = spread.arrival_hours(ros, src, g.meta["cell_m"], req.horizon_hours)
    arrival[~g.mask] = np.inf
    bp = np.asarray(g.daily("burn_prob")[i], dtype=np.float32)
    assessed = risk.assess(communities_static(), {"ewfi": day["ewfi"] * s, "fdr": day["fdr"], "arrival": arrival,
                                                  "burn_prob": bp}, g.static, g.meta["cell_m"])
    sid = str(next(_ids))
    SCENARIOS[sid] = {"arrival": arrival, "assessments": assessed, "request": req.model_dump()}
    while len(SCENARIOS) > 20:
        SCENARIOS.popitem(last=False)
    by = {c["id"]: c for c in communities_static()}
    hit = sorted((a for a in assessed if a["warning_level"] in ("order", "alert")),
                 key=lambda a: a["arrival_hours"] if a["arrival_hours"] is not None else 1e9)
    reach = np.isfinite(arrival) & g.mask
    return {
        "scenario_id": sid, "request": req.model_dump(),
        "tile_url": f"/ab/tiles/arrival/scenario-{sid}/{{z}}/{{x}}/{{y}}.png",
        "area_reached_ha": int(reach.sum() * g.meta["cell_m"] ** 2 / 10_000),
        "ignition_ros_m_per_min": round(float(ros[r, c]), 2),
        "threatened": [{"community_id": a["community_id"], "community": by[a["community_id"]]["name"],
                        "lat": by[a["community_id"]]["lat"], "lon": by[a["community_id"]]["lon"],
                        "population": by[a["community_id"]]["population"], **{k: a[k] for k in (
                            "warning_level", "warning_label", "warning_reason", "arrival_hours", "risk_score", "factors", "raw")}}
                       for a in hit],
    }
