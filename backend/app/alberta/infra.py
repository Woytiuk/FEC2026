"""Alberta communities and road network from the sim package (static/infrastructure, Overture
Maps 2026-11-18, mostly OpenStreetMap-derived) and hospitals from StatCan ODHF."""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree

from ..config import REPO_DIR, get_config

ROAD_CLASSES = ["motorway", "trunk", "primary", "secondary", "tertiary"]
_TO_LL = Transformer.from_crs("EPSG:3978", "EPSG:4326", always_xy=True)
_TO_3978 = Transformer.from_crs("EPSG:4326", "EPSG:3978", always_xy=True)


def _infra(sim: Path) -> Path:
    return sim / "static" / "infrastructure" / "fec_infrastructure_noroads_EPSG3978.gpkg"


def alberta_boundary(sim: Path):
    b = gpd.read_file(_infra(sim), layer="region_boundaries")
    return b[b["province"] == "AB"].geometry.union_all()


def load_hospitals(sim: Path) -> pd.DataFrame:
    """Alberta hospitals from StatCan's Open Database of Healthcare Facilities (ODHF), the same
    file and filter the front end uses (frontend/public/data/odhf.csv: Pruid 48, facility type
    "Hospitals", with coordinates). The 63 Alberta hospitals with no coordinates are left out."""
    path = REPO_DIR / get_config()["alberta"]["hospitals_csv"]
    d = pd.read_csv(path, encoding="latin-1", dtype=str)
    h = d[(d["Pruid"] == "48") & (d["odhf_facility_type"] == "Hospitals")].copy()
    h["lat"] = pd.to_numeric(h["latitude"], errors="coerce")
    h["lon"] = pd.to_numeric(h["longitude"], errors="coerce")
    h = h.dropna(subset=["lat", "lon"])
    h["x"], h["y"] = _TO_3978.transform(h["lon"].values, h["lat"].values)
    h["name"] = h["facility_name"].str.title()
    h["facility_type"] = h["source_facility_type"]
    return h[["name", "facility_type", "x", "y", "lat", "lon"]].reset_index(drop=True)


def _kind(row) -> str:
    t = row["facility_type"].strip() if isinstance(row["facility_type"], str) else ""
    if t:
        return t
    n = row["name"].lower() if isinstance(row["name"], str) else ""
    for k in ("hamlet", "village", "town", "city"):
        if n.startswith(k) or f"{k} of" in n:
            return k
    return "other"


def load_communities(sim: Path, hospitals: pd.DataFrame) -> pd.DataFrame:
    """Populated places in Alberta, cleaned.

    * Blank-type points within 20 km of a city are mostly city neighbourhoods
      (e.g. "Mill Woods", "Edmonton South West"); they are dropped so a city is counted once.
    * Same name within 2 km is a duplicate.
    * Missing population gets a default by kind (config), flagged population_estimated.
    """
    cfg = get_config()["alberta"]
    c = gpd.read_file(_infra(sim), layer="communities")
    c = c[c["province"] == "AB"].copy()
    c["x"], c["y"] = c.geometry.x, c.geometry.y
    c["kind"] = c.apply(_kind, axis=1)
    cities = c[c["kind"] == "city"][["x", "y"]].values
    if len(cities):
        d, _ = cKDTree(cities).query(c[["x", "y"]].values)
        c = c[~((c["kind"] == "other") & (d < 20000))]
    c["key"] = c["name"].str.lower() + "_" + (c["x"] // 2000).astype(int).astype(str) + "_" + (c["y"] // 2000).astype(int).astype(str)
    c = c.sort_values("population", ascending=False, na_position="last").drop_duplicates("key")
    defaults = cfg["community_population_default"]
    c["population_estimated"] = c["population"].isna()
    c["population"] = [int(p) if pd.notna(p) else defaults.get(k, defaults["other"])
                       for p, k in zip(c["population"], c["kind"])]
    c["lon"], c["lat"] = _TO_LL.transform(c["x"].values, c["y"].values)
    if len(hospitals):
        d, i = cKDTree(hospitals[["x", "y"]].values).query(c[["x", "y"]].values)
        c["hospital_km"] = d / 1000.0
        c["nearest_hospital"] = hospitals["name"].values[i]
    else:
        c["hospital_km"], c["nearest_hospital"] = np.inf, None
    c = c.sort_values(["population", "name"], ascending=[False, True]).reset_index(drop=True)
    c["source_id"] = c["id"]
    return c[["source_id", "name", "kind", "x", "y", "lat", "lon", "population",
              "population_estimated", "hospital_km", "nearest_hospital"]]


def load_roads(sim: Path, boundary) -> gpd.GeoDataFrame:
    parts = []
    for name in ("fec_roads_highways_EPSG3978", "fec_roads_tertiary_EPSG3978"):
        z = sim / "static" / "infrastructure" / f"{name}.gpkg.zip"
        g = gpd.read_file(f"/vsizip/{z}/{name}.gpkg")
        parts.append(g[g["province"] == "AB"])
    r = pd.concat(parts, ignore_index=True)
    r = r.explode(index_parts=False).reset_index(drop=True)
    return r[r.geometry.geom_type == "LineString"]


def build_road_graph(roads: gpd.GeoDataFrame) -> dict:
    """Vertex-level road graph. OSM ways share vertices at intersections, so vertices rounded
    to 1 m become nodes and every pair of consecutive vertices is an edge."""
    speeds = get_config()["alberta"]["routes"]["speed_kmh"]
    keys, us, vs, cls, names = {}, [], [], [], []
    xs, ys = [], []
    name_list, name_idx = [], {}

    def node(x, y):
        k = (round(x), round(y))
        i = keys.get(k)
        if i is None:
            i = keys[k] = len(xs)
            xs.append(x)
            ys.append(y)
        return i

    for geom, rc, ref, nm in zip(roads.geometry, roads["road_class"], roads["ref"], roads["name"]):
        label = " / ".join(str(v) for v in (ref, nm) if isinstance(v, str) and v) or rc
        li = name_idx.setdefault(label, len(name_list))
        if li == len(name_list):
            name_list.append(label)
        ci = ROAD_CLASSES.index(rc) if rc in ROAD_CLASSES else len(ROAD_CLASSES) - 1
        coords = list(geom.coords)
        prev = node(*coords[0][:2])
        for pt in coords[1:]:
            cur = node(*pt[:2])
            if cur != prev:
                us.append(prev)
                vs.append(cur)
                cls.append(ci)
                names.append(li)
            prev = cur
    xy = np.column_stack([xs, ys])
    u, v = np.array(us, dtype=np.int32), np.array(vs, dtype=np.int32)
    length = np.hypot(*(xy[u] - xy[v]).T).astype(np.float32)
    speed = np.array([speeds[c] for c in ROAD_CLASSES], dtype=np.float32)[np.array(cls)]
    lon, lat = _TO_LL.transform(xy[:, 0], xy[:, 1])
    return {"node_xy": xy, "node_ll": np.column_stack([lon, lat]).astype(np.float32),
            "u": u, "v": v, "length_m": length, "minutes": length / 1000 / speed * 60,
            "road_class": np.array(cls, dtype=np.uint8), "name_idx": np.array(names, dtype=np.int32),
            "names": np.array(name_list, dtype=object)}


def road_exits(graph: dict, x: float, y: float, radius_m: float = 5000) -> int:
    """Number of distinct directions (30 degree sectors) in which roads leave a circle around a point."""
    xy = graph["node_xy"]
    inside = np.hypot(xy[:, 0] - x, xy[:, 1] - y) <= radius_m
    u, v = graph["u"], graph["v"]
    cross = inside[u] != inside[v]
    if not cross.any():
        return 0
    outer = np.where(inside[u[cross]], v[cross], u[cross])
    ang = np.degrees(np.arctan2(xy[outer, 1] - y, xy[outer, 0] - x)) % 360
    return int(len(np.unique((ang // 30).astype(int))))
