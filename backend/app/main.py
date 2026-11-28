"""FastAPI routes. Run from backend/:  uvicorn app.main:app --reload"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import data_loader, pipeline
from .config import get_config
from .db import Result, Scenario, SessionLocal, init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as s:
        data_loader.seed_database(s)
    yield


app = FastAPI(title="Canadian Wildfire Risk & Response API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


def get_session():
    with SessionLocal() as s:
        yield s


class LatLon(BaseModel):
    lat: float
    lon: float


class Caps(BaseModel):
    buses: int | None = None
    fire_crews: int | None = None
    ambulances: int | None = None
    food_water_kits: int | None = None


class SimulateRequest(BaseModel):
    wind_speed: float | None = Field(None, ge=0, le=150, description="km/h")
    wind_dir: float | None = Field(None, ge=0, lt=360, description="degrees, direction wind blows FROM")
    ignition: LatLon | None = None
    caps: Caps = Caps()
    plan_type: str = Field("people_first", pattern="^(people_first|infrastructure_first|wind_shift)$")
    runs: int | None = Field(None, ge=1, le=500, description="Monte Carlo runs")
    seed: int | None = 0


@app.get("/health")
def health():
    return {"status": "ok"}


def _point(props: dict, lat: float, lon: float) -> dict:
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props}


@app.get("/layers")
def layers(session: Session = Depends(get_session)):
    comms, facs = pipeline.load_entities(session)
    roads = data_loader.load_road_graph()
    road_features = [{
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [
            [roads.nodes[a]["lon"], roads.nodes[a]["lat"]], [roads.nodes[b]["lon"], roads.nodes[b]["lat"]]]},
        "properties": {"from": a, "to": b, "length_km": round(d["length_km"], 1)},
    } for a, b, d in roads.edges(data=True)]
    shelters = [_point({"name": n, "shelter": True}, roads.nodes[n]["lat"], roads.nodes[n]["lon"])
                for n in roads.nodes if roads.nodes[n]["shelter"]]
    fc = lambda feats: {"type": "FeatureCollection", "features": feats}  # noqa: E731
    return {
        "study_area": get_config()["study_area"],
        "communities": fc([_point(c, c["lat"], c["lon"]) for c in comms]),
        "facilities": fc([_point(f, f["lat"], f["lon"]) for f in facs]),
        "roads": fc(road_features),
        "shelters": fc(shelters),
    }


@app.post("/simulate")
def simulate(req: SimulateRequest, session: Session = Depends(get_session)):
    sim = get_config()["simulation"]
    wind_speed = req.wind_speed if req.wind_speed is not None else sim["default_wind"]["speed_kmh"]
    wind_dir = req.wind_dir if req.wind_dir is not None else sim["default_wind"]["dir_deg"]
    ign = req.ignition or LatLon(**sim["default_ignition"])
    caps = {**pipeline.default_caps(), **req.caps.model_dump(exclude_none=True)}

    out = pipeline.run(session, wind_speed, wind_dir, (ign.lat, ign.lon), caps, req.plan_type,
                       runs=req.runs, seed=req.seed)

    scenario = Scenario(inputs=out["inputs"], plan_type=req.plan_type)
    session.add(scenario)
    session.flush()
    assigned = out["plan"]["resources"]["assigned"]
    for e in out["impacts"]["communities"] + out["impacts"]["facilities"]:
        session.add(Result(scenario_id=scenario.id, entity_id=f"{e['kind']}:{e['id']}",
                           burn_prob=e["burn_prob"], arrival_hours=e["arrival_hours"],
                           severity=e["severity"], impact_type=e["impact_type"],
                           assigned_resources=assigned.get(e["name"], {})))
    session.commit()
    return {"scenario_id": scenario.id, **out}


@app.get("/scenarios")
def scenarios(session: Session = Depends(get_session)):
    rows = session.query(Scenario).order_by(Scenario.id.desc()).all()
    out = []
    for s in rows:
        results = session.query(Result).filter_by(scenario_id=s.id).all()
        out.append({"id": s.id, "created_at": s.created_at.isoformat(), "plan_type": s.plan_type,
                    "inputs": s.inputs,
                    "entities_impacted": sum(r.impact_type != "none" for r in results),
                    "max_severity": max((r.severity for r in results), default=0)})
    return out


@app.get("/scenarios/{scenario_id}")
def scenario_detail(scenario_id: int, session: Session = Depends(get_session)):
    s = session.get(Scenario, scenario_id)
    if not s:
        raise HTTPException(404, "scenario not found")
    results = session.query(Result).filter_by(scenario_id=s.id).all()
    return {"id": s.id, "created_at": s.created_at.isoformat(), "plan_type": s.plan_type, "inputs": s.inputs,
            "results": [{"entity_id": r.entity_id, "burn_prob": r.burn_prob, "arrival_hours": r.arrival_hours,
                         "severity": r.severity, "impact_type": r.impact_type,
                         "assigned_resources": r.assigned_resources} for r in results]}
