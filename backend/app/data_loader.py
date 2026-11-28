"""Stage 1: Data.

Loads raw inputs into SQLite (vector data) and builds rasters for the study area.

PLACEHOLDER DATA: the communities, facilities, roads and rasters below are
hand-entered approximations of the Jasper area so the pipeline runs end to end.
Swap each loader for the real source listed in ARCHITECTURE.md:
  - weather       -> CWFIS Datamart / MSC GeoMet
  - fuel raster   -> NRCan FBP Fuel Types 2024 (GeoTIFF, via rasterio)
  - elevation     -> CDEM / HRDEM (GeoTIFF)
  - burn_history  -> Canadian National Fire Database polygons
  - facilities    -> StatCan ODHF + OpenStreetMap
  - communities   -> 2021 Census
  - roads         -> OpenStreetMap via osmnx
"""
from __future__ import annotations

import math
from datetime import datetime

import networkx as nx
import numpy as np
from sqlalchemy.orm import Session

from .config import get_config
from .db import BurnHistory, Community, Facility, Weather

# name, lat, lon, population, pct_over_65
COMMUNITIES = [
    ("Jasper townsite", 52.8737, -118.0814, 4738, 0.14),
    ("Jasper Park Lodge area", 52.8850, -118.0600, 600, 0.10),
    ("Whistlers Campground", 52.8480, -118.0740, 2000, 0.20),
    ("Pocahontas", 53.1950, -117.9150, 150, 0.12),
    ("Brule", 53.3000, -117.8600, 150, 0.25),
    ("Hinton", 53.4040, -117.5850, 9817, 0.13),
]

# name, type, lat, lon, material
FACILITIES = [
    ("Seton Healthcare Centre (Jasper)", "healthcare", 52.8800, -118.0790, "masonry"),
    ("Hinton Healthcare Centre", "healthcare", 53.4070, -117.5750, "concrete"),
    ("Jasper water treatment plant", "food_water", 52.8780, -118.0920, "concrete"),
    ("Jasper grocery", "food_water", 52.8770, -118.0810, "wood"),
    ("Jasper substation", "power", 52.8700, -118.0700, "steel"),
    ("Hwy 16 Athabasca River bridge", "road", 52.8900, -118.0500, "concrete"),
    ("Hwy 16 / Hwy 93 junction", "road", 52.8650, -118.0850, "concrete"),
    ("Hinton-area ranch", "farming", 53.3500, -117.7000, "wood"),
]

# Road graph nodes: id -> (lat, lon). Shelters are where evacuees are safe.
ROAD_NODES = {
    "jasper": (52.8737, -118.0814),
    "jpl": (52.8850, -118.0600),
    "whistlers": (52.8480, -118.0740),
    "hwy93_s": (52.7600, -118.1000),
    "exit_south": (52.7100, -118.0800),   # toward Icefields Parkway
    "hwy16_w": (52.8800, -118.2500),
    "exit_west": (52.8700, -118.3900),    # Yellowhead Pass toward Valemount, BC
    "hwy16_e1": (52.9500, -117.9800),
    "hwy16_e2": (53.1000, -117.9300),
    "pocahontas": (53.1950, -117.9150),
    "brule_jct": (53.2800, -117.8000),
    "brule": (53.3000, -117.8600),
    "hinton": (53.4040, -117.5850),
}
ROAD_EDGES = [
    ("jasper", "jpl"), ("jasper", "whistlers"), ("whistlers", "hwy93_s"),
    ("hwy93_s", "exit_south"), ("jasper", "hwy16_w"), ("hwy16_w", "exit_west"),
    ("jpl", "hwy16_e1"), ("jasper", "hwy16_e1"), ("hwy16_e1", "hwy16_e2"),
    ("hwy16_e2", "pocahontas"), ("pocahontas", "brule_jct"), ("brule_jct", "brule"),
    ("brule_jct", "hinton"),
]
SHELTERS = {"hinton", "exit_west", "exit_south"}

# Approximate fuel-reducing burns near Jasper (WKT lon lat).
BURN_HISTORY = [
    (2017, "POLYGON((-118.12 52.90, -118.08 52.90, -118.08 52.93, -118.12 52.93, -118.12 52.90))"),
    (2019, "POLYGON((-118.05 52.83, -118.01 52.83, -118.01 52.86, -118.05 52.86, -118.05 52.83))"),
]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def seed_database(session: Session) -> None:
    """Insert placeholder data if tables are empty."""
    if session.query(Community).count() == 0:
        session.add_all(
            Community(name=n, lat=la, lon=lo, population=p, pct_over_65=o)
            for n, la, lo, p, o in COMMUNITIES
        )
    if session.query(Facility).count() == 0:
        session.add_all(
            Facility(name=n, type=t, lat=la, lon=lo, material=m) for n, t, la, lo, m in FACILITIES
        )
    if session.query(Weather).count() == 0:
        # Roughly the conditions on 22 July 2024 (hot, dry, gusty from the SSW).
        session.add(Weather(timestamp=datetime(2024, 7, 22, 18), wind_speed=30, wind_dir=200,
                            temp=30, rh=20, fwi=35))
    if session.query(BurnHistory).count() == 0:
        session.add_all(BurnHistory(year=y, geometry=g) for y, g in BURN_HISTORY)
    session.commit()


def load_road_graph() -> nx.Graph:
    g = nx.Graph()
    for node, (lat, lon) in ROAD_NODES.items():
        g.add_node(node, lat=lat, lon=lon, shelter=node in SHELTERS)
    for a, b in ROAD_EDGES:
        (la1, lo1), (la2, lo2) = ROAD_NODES[a], ROAD_NODES[b]
        g.add_edge(a, b, length_km=haversine_km(la1, lo1, la2, lo2))
    return g


def parse_wkt_box(wkt: str) -> tuple[float, float, float, float]:
    """Bounding box (lon_min, lat_min, lon_max, lat_max) of a simple WKT polygon."""
    coords = wkt[wkt.index("((") + 2 : wkt.index("))")].split(",")
    pts = [tuple(map(float, c.split())) for c in coords]
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    return min(lons), min(lats), max(lons), max(lats)


def load_rasters(seed: int = 42) -> dict[str, np.ndarray]:
    """Synthetic elevation (m) and fuel load (0-1) on the study grid.

    The Athabasca valley runs roughly from Jasper (SW) to Hinton (NE); terrain rises
    away from it, and cells above ~2300 m are bare rock (no fuel).
    """
    cfg = get_config()["study_area"]
    rows, cols = cfg["grid_rows"], cfg["grid_cols"]
    rng = np.random.default_rng(seed)
    r, c = np.mgrid[0:rows, 0:cols]
    # Valley line from (row ~46, col ~21) Jasper to (row ~4, col ~54) Hinton.
    r0, c0, r1, c1 = 46, 21, 4, 54
    num = np.abs((c1 - c0) * (r0 - r) - (r1 - r0) * (c0 - c))
    dist = num / math.hypot(c1 - c0, r1 - r0)
    elevation = 1050 + 90 * dist + rng.normal(0, 60, (rows, cols))
    elevation = np.clip(elevation, 950, 3200)

    fuel = np.clip(rng.normal(0.75, 0.15, (rows, cols)), 0.2, 1.0)  # mostly conifer
    fuel[elevation > 2300] = 0.0  # rock / ice
    return {"elevation": elevation, "fuel": fuel}
