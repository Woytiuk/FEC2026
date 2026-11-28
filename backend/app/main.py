"""FastAPI routes. Run from backend/:  uvicorn app.main:app --reload"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import data_loader, pipeline
from .alberta.api import router as alberta_router
from .config import get_config
from .db import Result, Scenario, SessionLocal, init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Canadian Wildfire Risk & Response API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(alberta_router)  # Alberta 1 km grid outputs, see app/alberta/


def get_session():
    with SessionLocal() as s:
        yield s


def check_region(region: str) -> str:
    if region not in get_config()["regions"]:
        raise HTTPException(404, f"unknown region '{region}', expected one of {sorted(get_config()['regions'])}")
    return region


class LatLon(BaseModel):
    lat: float
    lon: float


class BBox(BaseModel):
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float


class Caps(BaseModel):
    buses: int | None = None
    fire_crews: int | None = None
    ambulances: int | None = None
    food_water_kits: int | None = None


class SimulateRequest(BaseModel):
    region: str = Field(description="bc, ab, sk, yt or nt")
    ignition: LatLon
    aoi: BBox | None = Field(None, description="area of interest inside the region; defaults to the whole region")
    cell_km: float | None = Field(None, gt=0, le=50)
    wind_speed: float | None = Field(None, ge=0, le=150, description="km/h; defaults to latest weather")
    wind_dir: float | None = Field(None, ge=0, lt=360, description="degrees the wind blows FROM")
    caps: Caps = Caps()
    plan_type: str = Field("people_first", pattern="^(people_first|infrastructure_first|wind_shift)$")
    runs: int | None = Field(None, ge=1, le=500, description="Monte Carlo runs")
    seed: int | None = 0


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/regions")
def regions(session: Session = Depends(get_session)):
    """Configured regions and how much of their data has been ingested."""
    return [{"code": code, **r, "data": data_loader.region_status(session, code)}
            for code, r in get_config()["regions"].items()]


def _point(props: dict, lat: float, lon: float) -> dict:
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props}


def _fc(features: list) -> dict:
    return {"type": "FeatureCollection", "features": features}


@app.get("/layers/{region}")
def layers(region: str, session: Session = Depends(get_session)):
    """Base data for one region as GeoJSON. Layers not yet ingested come back empty."""
    check_region(region)
    comms = data_loader.load_communities(session, region)
    facs = data_loader.load_facilities(session, region)
    try:
        roads = data_loader.load_road_graph(region)
    except data_loader.DataNotAvailable:
        roads = None
    road_features, shelters = [], []
    if roads is not None:
        road_features = [{
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [
                [roads.nodes[a]["lon"], roads.nodes[a]["lat"]], [roads.nodes[b]["lon"], roads.nodes[b]["lat"]]]},
            "properties": {"from": a, "to": b, "length_km": round(d["length_km"], 1)},
        } for a, b, d in roads.edges(data=True)]
        shelters = [_point({"id": n, "shelter": True}, roads.nodes[n]["lat"], roads.nodes[n]["lon"])
                    for n in roads.nodes if roads.nodes[n]["shelter"]]
    return {
        "region": {"code": region, **get_config()["regions"][region]},
        "communities": _fc([_point(c, c["lat"], c["lon"]) for c in comms]),
        "facilities": _fc([_point(f, f["lat"], f["lon"]) for f in facs]),
        "roads": _fc(road_features),
        "shelters": _fc(shelters),
    }


@app.post("/simulate")
def simulate(req: SimulateRequest, session: Session = Depends(get_session)):
    check_region(req.region)
    caps = {**pipeline.default_caps(), **req.caps.model_dump(exclude_none=True)}
    try:
        out = pipeline.run(session, req.region, (req.ignition.lat, req.ignition.lon), caps, req.plan_type,
                           wind_speed=req.wind_speed, wind_dir=req.wind_dir,
                           aoi=req.aoi.model_dump() if req.aoi else None, cell_km=req.cell_km,
                           runs=req.runs, seed=req.seed)
    except data_loader.DataNotAvailable as e:
        raise HTTPException(409, f"data not loaded: {e}")
    except pipeline.InvalidRequest as e:
        raise HTTPException(422, str(e))

    scenario = Scenario(region=req.region, inputs=out["inputs"], plan_type=req.plan_type)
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
def scenarios(region: str | None = None, session: Session = Depends(get_session)):
    q = session.query(Scenario)
    if region:
        q = q.filter_by(region=check_region(region))
    out = []
    for s in q.order_by(Scenario.id.desc()).all():
        results = session.query(Result).filter_by(scenario_id=s.id).all()
        out.append({"id": s.id, "created_at": s.created_at.isoformat(), "region": s.region,
                    "plan_type": s.plan_type, "inputs": s.inputs,
                    "entities_impacted": sum(r.impact_type != "none" for r in results),
                    "max_severity": max((r.severity for r in results), default=0)})
    return out


@app.get("/scenarios/{scenario_id}")
def scenario_detail(scenario_id: int, session: Session = Depends(get_session)):
    s = session.get(Scenario, scenario_id)
    if not s:
        raise HTTPException(404, "scenario not found")
    results = session.query(Result).filter_by(scenario_id=s.id).all()
    return {"id": s.id, "created_at": s.created_at.isoformat(), "region": s.region, "plan_type": s.plan_type,
            "inputs": s.inputs,
            "results": [{"entity_id": r.entity_id, "burn_prob": r.burn_prob, "arrival_hours": r.arrival_hours,
                         "severity": r.severity, "impact_type": r.impact_type,
                         "assigned_resources": r.assigned_resources} for r in results]}
