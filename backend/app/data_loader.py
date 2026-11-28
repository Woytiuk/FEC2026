"""Stage 1: Data.

Two halves:

* **Ingest** (`ingest_*`): one function per raw source. Each downloads or reads the
  raw files in data/raw/, clips them to a region and writes them to SQLite (vector
  data) or data/processed/<region>/ (rasters, road graph). These are stubs until
  data acquisition is done.
* **Load** (`load_*`): what the pipeline calls. Reads only from SQLite and
  data/processed/, so the pipeline never depends on how the data was acquired.
  Raises DataNotAvailable when a region has not been ingested yet.

Processed file formats, per region (data/processed/<region>/):
  rasters.npz   arrays `fuel` (0-1 fuel load, 0 = non-fuel) and `elevation` (m), same shape
  rasters.json  {"lat_min", "lat_max", "lon_min", "lon_max"} extent of the rasters
  roads.json    {"nodes": [{"id", "lat", "lon", "shelter": bool}], "edges": [{"from", "to"}]}
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import networkx as nx
import numpy as np
from sqlalchemy.orm import Session

from .config import DATA_DIR, get_region
from .db import BurnHistory, Community, Facility, Weather

FACILITY_TYPES = {"food_water", "healthcare", "road", "power", "farming"}


class DataNotAvailable(RuntimeError):
    """A region's data has not been ingested yet."""


def processed_dir(region: str) -> Path:
    return DATA_DIR / "processed" / region


# ---------------------------------------------------------------- ingest (stubs)

def ingest_weather(session: Session, region: str) -> None:
    """Fire Weather Index, wind, temperature, RH -> `weather` table.
    Source: CWFIS Datamart / Environment Canada MSC GeoMet API."""
    raise NotImplementedError


def ingest_fuel_and_elevation(region: str) -> None:
    """-> data/processed/<region>/rasters.npz + rasters.json.
    Sources: NRCan FBP Fuel Types 2024 (30 m GeoTIFF); CDEM / HRDEM. Use rasterio to
    clip to the region and resample both onto one grid; map FBP fuel codes to 0-1 load."""
    raise NotImplementedError


def ingest_burn_history(session: Session, region: str) -> None:
    """Past fire perimeters (act as firebreaks) -> `burn_history` table (WKT).
    Source: Canadian National Fire Database (CNFDB) polygons."""
    raise NotImplementedError


def ingest_communities(session: Session, region: str) -> None:
    """Population centres with population and share over 65 -> `communities` table.
    Source: Statistics Canada 2021 Census."""
    raise NotImplementedError


def ingest_facilities(session: Session, region: str) -> None:
    """Hospitals, water/food, power, farms, key road assets -> `facilities` table.
    Sources: StatCan ODHF (healthcare), OpenStreetMap (the rest)."""
    raise NotImplementedError


def ingest_roads(region: str) -> None:
    """Road network + shelter nodes -> data/processed/<region>/roads.json.
    Source: OpenStreetMap via osmnx (simplify to major roads for speed)."""
    raise NotImplementedError


# ---------------------------------------------------------------- load

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _in_bbox(q, model, bbox: dict | None):
    if bbox:
        q = q.filter(model.lat.between(bbox["lat_min"], bbox["lat_max"]),
                     model.lon.between(bbox["lon_min"], bbox["lon_max"]))
    return q


def load_communities(session: Session, region: str, bbox: dict | None = None) -> list[dict]:
    q = _in_bbox(session.query(Community).filter_by(region=region), Community, bbox)
    return [{"id": c.id, "name": c.name, "lat": c.lat, "lon": c.lon, "population": c.population,
             "pct_over_65": c.pct_over_65} for c in q.all()]


def load_facilities(session: Session, region: str, bbox: dict | None = None) -> list[dict]:
    q = _in_bbox(session.query(Facility).filter_by(region=region), Facility, bbox)
    return [{"id": f.id, "name": f.name, "type": f.type, "lat": f.lat, "lon": f.lon,
             "material": f.material} for f in q.all()]


def load_burn_history(session: Session, region: str) -> list[str]:
    return [b.geometry for b in session.query(BurnHistory).filter_by(region=region).all()]


def latest_weather(session: Session, region: str) -> dict | None:
    w = session.query(Weather).filter_by(region=region).order_by(Weather.timestamp.desc()).first()
    if not w:
        return None
    return {"timestamp": w.timestamp.isoformat(), "wind_speed": w.wind_speed, "wind_dir": w.wind_dir,
            "temp": w.temp, "rh": w.rh, "fwi": w.fwi}


def load_rasters(region: str) -> dict:
    """Returns {"fuel", "elevation", "extent"}."""
    get_region(region)
    d = processed_dir(region)
    if not (d / "rasters.npz").exists():
        raise DataNotAvailable(f"no fuel/elevation rasters for '{region}' (expected {d / 'rasters.npz'})")
    arrays = np.load(d / "rasters.npz")
    extent = json.loads((d / "rasters.json").read_text())
    return {"fuel": arrays["fuel"], "elevation": arrays["elevation"], "extent": extent}


def load_road_graph(region: str) -> nx.Graph:
    get_region(region)
    path = processed_dir(region) / "roads.json"
    if not path.exists():
        raise DataNotAvailable(f"no road graph for '{region}' (expected {path})")
    data = json.loads(path.read_text())
    g = nx.Graph()
    for n in data["nodes"]:
        g.add_node(n["id"], lat=n["lat"], lon=n["lon"], shelter=bool(n.get("shelter")))
    for e in data["edges"]:
        a, b = g.nodes[e["from"]], g.nodes[e["to"]]
        g.add_edge(e["from"], e["to"], length_km=e.get("length_km") or haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]))
    return g


def region_status(session: Session, region: str) -> dict:
    """What has been ingested for a region."""
    d = processed_dir(region)
    return {
        "communities": session.query(Community).filter_by(region=region).count(),
        "facilities": session.query(Facility).filter_by(region=region).count(),
        "weather_rows": session.query(Weather).filter_by(region=region).count(),
        "burn_history": session.query(BurnHistory).filter_by(region=region).count(),
        "rasters": (d / "rasters.npz").exists(),
        "roads": (d / "roads.json").exists(),
    }


def parse_wkt_box(wkt: str) -> tuple[float, float, float, float]:
    """Bounding box (lon_min, lat_min, lon_max, lat_max) of a simple WKT polygon.
    TODO: use shapely once real CNFDB polygons are loaded."""
    coords = wkt[wkt.index("((") + 2 : wkt.index("))")].split(",")
    pts = [tuple(map(float, c.split())) for c in coords]
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    return min(lons), min(lats), max(lons), max(lats)
