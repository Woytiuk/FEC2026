"""Escape routes on the Alberta road network (OSM motorway to tertiary, from the sim package).

For a day (or a what-if scenario), using area risk and active fires, not fire arrival time:
1. Close every road segment within `closed_fire_km` of an active fire, or in a cell whose area
   hazard is >= `closed_hazard`.
2. Safe destinations = towns and cities with a hospital within `destination_hospital_km`, no
   active fire within `safe_fire_km`, and no Alert or Order themselves.
3. Fastest path (Dijkstra, travel time from road class speeds) from the community's nearest
   road node to a safe destination, plus alternatives to other destinations.
Each route reports the highest hazard it crosses and how close it passes to a fire, and is
flagged at_risk past the config thresholds.
"""
from __future__ import annotations

import math
import pickle
from functools import lru_cache

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from ..config import get_config
from .grid import get_grid


@lru_cache
def road_graph() -> dict:
    with open(get_grid().dir / "roads.pkl", "rb") as f:
        return pickle.load(f)


@lru_cache
def edge_index() -> csr_matrix:
    """Sparse lookup (node, node) -> edge index + 1, to name the roads a path uses."""
    g = road_graph()
    n = len(g["node_xy"])
    u, v = g["u"].astype(np.int64), g["v"].astype(np.int64)
    _, first = np.unique(np.minimum(u, v) * n + np.maximum(u, v), return_index=True)
    u, v, e = u[first], v[first], first + 1
    return csr_matrix((np.concatenate([e, e]), (np.concatenate([u, v]), np.concatenate([v, u]))), shape=(n, n))


def _matrix(g: dict, closed: np.ndarray) -> csr_matrix:
    keep = ~closed
    u, v, w = g["u"][keep], g["v"][keep], g["minutes"][keep].astype(np.float64)
    w = np.maximum(w, 1e-4)  # csgraph drops explicit zeros
    n = len(g["node_xy"])
    return csr_matrix((np.concatenate([w, w]), (np.concatenate([u, v]), np.concatenate([v, u]))), shape=(n, n))


class RoutePlan:
    """Routing state for one day or scenario: closures, safe destinations, nearest-safe tree."""

    def __init__(self, hazard: np.ndarray, fire_dist_km: np.ndarray, communities: list[dict],
                 warnings: dict[int, str], fire_km: dict[int, float | None]):
        cfg = get_config()["alberta"]["routes"]
        g = road_graph()
        self.g = g
        self.hazard_flat = np.nan_to_num(np.asarray(hazard, dtype=np.float32).ravel(), nan=0.0)
        self.fire_flat = np.asarray(fire_dist_km, dtype=np.float32).ravel()
        cells = g["edge_cell"]
        self.closed = (self.fire_flat[cells] <= cfg["closed_fire_km"]) | (self.hazard_flat[cells] >= cfg["closed_hazard"])
        self.A = _matrix(g, self.closed)
        self.by_id = {c["id"]: c for c in communities}
        self.dest = [c for c in communities
                     if c["kind"] in cfg["destination_types"] and c["hospital_km"] <= cfg["destination_hospital_km"]
                     and c.get("road_node") is not None and warnings.get(c["id"], "none") not in ("alert", "order")
                     and (fire_km.get(c["id"]) is None or fire_km[c["id"]] > cfg["safe_fire_km"])]
        self.dest_by_node = {}
        for c in self.dest:
            self.dest_by_node.setdefault(c["road_node"], c)

    # ------------------------------------------------------------ helpers
    def _path(self, pred: np.ndarray, start: int) -> list[int]:
        path, n = [start], start
        while pred[n] >= 0:
            n = int(pred[n])
            path.append(n)
        return path  # start ... destination

    def _feature(self, community: dict, nodes: list[int], minutes: float, dest: dict, kind: str) -> dict:
        g = self.g
        ll = g["node_ll"][nodes]
        km = float(np.hypot(*np.diff(g["node_xy"][nodes], axis=0).T).sum() / 1000) if len(nodes) > 1 else 0.0
        # edges along the path, to report road names and fire exposure
        a, b = np.array(nodes[:-1]), np.array(nodes[1:])
        cells = self._cells_along(ll)
        cfg = get_config()["alberta"]["routes"]
        max_haz = float(self.hazard_flat[cells].max()) if len(cells) else 0.0
        min_fire = float(self.fire_flat[cells].min()) if len(cells) else math.inf
        names = self._road_names(a, b)
        eidx = np.asarray(edge_index()[a, b]).ravel() - 1 if len(a) else np.array([], int)
        eidx = eidx[eidx >= 0]
        closed_km = float(g["length_m"][eidx][self.closed[eidx]].sum() / 1000) if len(eidx) else 0.0
        return {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": ll[::max(1, len(ll) // 2000)].round(5).tolist()
                         + [ll[-1].round(5).tolist()]},
            "properties": {
                "route": kind, "from_id": community["id"], "from": community["name"],
                "to_id": dest["id"], "to": dest["name"], "to_hospital_km": round(dest["hospital_km"], 1),
                "minutes": round(minutes, 1), "km": round(km, 1), "roads": names,
                "max_hazard": round(max_haz, 1), "closed_km": round(closed_km, 1),
                "closest_fire_km": None if not math.isfinite(min_fire) else round(min_fire, 1),
                "at_risk": bool(max_haz >= cfg["at_risk_hazard"] or min_fire <= cfg["at_risk_fire_km"] or closed_km > 0),
            },
        }

    def _cells_along(self, ll: np.ndarray) -> np.ndarray:
        grid = get_grid()
        r, c = grid.latlon_to_rc(ll[:, 1], ll[:, 0])
        ok = (r >= 0) & (r < grid.rows) & (c >= 0) & (c < grid.cols)
        return np.unique(r[ok] * grid.cols + c[ok])

    def _road_names(self, a: np.ndarray, b: np.ndarray) -> list[str]:
        if len(a) == 0:
            return []
        idx = np.asarray(edge_index()[a, b]).ravel() - 1
        out = []
        for i in idx[idx >= 0]:
            n = str(self.g["names"][self.g["name_idx"][i]])
            if not out or out[-1] != n:
                out.append(n)
        return out[:25]

    # ------------------------------------------------------------ public
    def route(self, community_id: int, alternatives: int = 1) -> dict:
        c = self.by_id.get(community_id)
        if c is None:
            raise KeyError(community_id)
        base = {"community_id": community_id, "community": c["name"], "closed_road_segments": int(self.closed.sum()),
                "safe_destinations": len(self.dest)}
        start = c.get("road_node")
        if start is None:
            return {**base, "status": "no_road_access", "routes": {"type": "FeatureCollection", "features": []},
                    "message": "No major road within 5 km: plan air or water evacuation."}
        base["community_is_safe_destination"] = any(d["id"] == community_id for d in self.dest)
        # People leave from inside their own town even when fire or high hazard is there, so roads within
        # leave_radius_km of the start are never closed for this community's route.
        A = self.A
        xy = self.g["node_xy"]
        near = np.hypot(*(xy - xy[start]).T) <= get_config()["alberta"]["routes"]["leave_radius_km"] * 1000
        reopen = self.closed & near[self.g["u"]] & near[self.g["v"]]
        if reopen.any():
            A = _matrix(self.g, self.closed & ~reopen)
        status, message = "ok", None
        dist, pred = dijkstra(A, directed=False, indices=start, return_predecessors=True)
        cands = sorted((dist[n], n) for n in self.dest_by_node if math.isfinite(dist[n]))
        if not cands:
            # Nothing open: find the least-bad way out, where closed roads cost `closed_penalty`
            # times their normal time. Planners see which closed stretch it needs (escort / reopen).
            g = self.g
            pen = get_config()["alberta"]["routes"]["closed_penalty"]
            w = np.where(self.closed & ~reopen, g["minutes"] * pen, g["minutes"]).astype(np.float64)
            A2 = _matrix({**g, "minutes": w}, np.zeros_like(self.closed))
            dist, pred = dijkstra(A2, directed=False, indices=start, return_predecessors=True)
            cands = sorted((dist[n], n) for n in self.dest_by_node if math.isfinite(dist[n]))
            if not cands:
                return {**base, "status": "no_safe_route", "routes": {"type": "FeatureCollection", "features": []},
                        "message": "No road connects to a safe town: priority for rescue / air evacuation."}
            status = "only_through_closed_roads"
            message = ("Every road out is closed by fire or very high hazard. The routes shown are the least-bad "
                       "options and cross closed stretches: needs an escort, road reopening, or air evacuation.")
        feats, used = [], set()
        for dmin, n in cands:
            d = self.dest_by_node[n]
            if d["id"] in used or d["id"] == community_id:
                continue
            p = self._path(pred, n)[::-1]
            minutes = float(dmin) if status == "ok" else float(self._minutes(p))
            feats.append(self._feature(c, p, minutes, d, "primary" if not feats else "alternative"))
            used.add(d["id"])
            if len(feats) > alternatives:
                break
        out = {**base, "status": status, "routes": {"type": "FeatureCollection", "features": feats}}
        if message:
            out["message"] = message
        return out

    def _minutes(self, nodes: list[int]) -> float:
        if len(nodes) < 2:
            return 0.0
        idx = np.asarray(edge_index()[np.array(nodes[:-1]), np.array(nodes[1:])]).ravel() - 1
        return float(self.g["minutes"][idx[idx >= 0]].sum())
