"""Stage 3: Impact Analysis (case part 2.2).

Scores communities and facilities 0-10 and marks each impact as direct (its cell
burns), indirect (it doesn't burn but loses road access to a shelter) or none.
"""
from __future__ import annotations

import math

import networkx as nx

from .config import get_config
from .data_loader import haversine_km
from .map_processing import Grid


def _cell_at_risk(grid: Grid, spread: dict, lat: float, lon: float, threshold: float, hours: float) -> bool:
    r, c = grid.cell(lat, lon)
    return spread["burn_probability"][r, c] >= threshold and spread["arrival_hours"][r, c] <= hours


def cut_roads(grid: Grid, roads: nx.Graph, spread: dict) -> tuple[nx.Graph, list[tuple[str, str]]]:
    """Remove road edges whose endpoints or midpoint sit in cells that burn soon."""
    sim = get_config()["simulation"]
    thr, hours = sim["burn_threshold"], sim["road_cut_hours"]
    g = roads.copy()
    cut = []
    for a, b in list(g.edges):
        pts = [(g.nodes[a]["lat"], g.nodes[a]["lon"]), (g.nodes[b]["lat"], g.nodes[b]["lon"])]
        pts.append(((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2))
        if any(_cell_at_risk(grid, spread, la, lo, thr, hours) for la, lo in pts):
            g.remove_edge(a, b)
            cut.append((a, b))
    return g, cut


def nearest_node(roads: nx.Graph, lat: float, lon: float) -> str | None:
    # TODO: use a spatial index (scipy cKDTree) once real road networks are loaded.
    if roads.number_of_nodes() == 0:
        return None
    return min(roads.nodes, key=lambda n: haversine_km(lat, lon, roads.nodes[n]["lat"], roads.nodes[n]["lon"]))


def has_shelter_access(g: nx.Graph, node: str | None) -> bool:
    if node is None:
        return False
    return any(g.nodes[s]["shelter"] for s in nx.node_connected_component(g, node))


def assess(communities: list[dict], facilities: list[dict], roads: nx.Graph, open_roads: nx.Graph) -> dict:
    """Communities/facilities must already carry burn_prob and arrival_hours (Stage 2 POIs)."""
    cfg = get_config()
    thr = cfg["simulation"]["burn_threshold"]
    vuln = cfg["impact"]["material_vulnerability"]
    indirect_sev = cfg["impact"]["indirect_severity"]

    def access(e: dict) -> bool:
        return has_shelter_access(open_roads, nearest_node(roads, e["lat"], e["lon"]))

    comm_out = []
    for c in communities:
        has_access = access(c)
        sev = 10 * c["burn_prob"] * (1 + c["pct_over_65"])
        if c["burn_prob"] >= thr:
            kind = "direct"
        elif not has_access:
            kind, sev = "indirect", max(sev, indirect_sev)
        else:
            kind = "none"
        comm_out.append({**c, "kind": "community", "severity": round(min(sev, 10), 2),
                         "impact_type": kind, "road_access": has_access})

    fac_out = []
    for f in facilities:
        has_access = access(f)
        sev = 10 * f["burn_prob"] * vuln.get(f["material"], 1.0)
        if f["burn_prob"] >= thr:
            kind = "direct"
        elif not has_access:
            kind, sev = "indirect", max(sev, indirect_sev)
        else:
            kind = "none"
        fac_out.append({**f, "kind": "facility", "severity": round(min(sev, 10), 2),
                        "impact_type": kind, "road_access": has_access})

    by_type: dict[str, list] = {}
    for f in fac_out:
        if f["impact_type"] != "none":
            by_type.setdefault(f["type"], []).append(f["name"])

    pop_at_risk = sum(c["population"] for c in comm_out if c["impact_type"] != "none")
    return {"communities": comm_out, "facilities": fac_out,
            "at_risk_infrastructure": by_type, "population_at_risk": pop_at_risk}


def sort_warnings(impacts: dict) -> list[dict]:
    """Everything impacted, most severe and soonest first."""
    items = [e for e in impacts["communities"] + impacts["facilities"] if e["impact_type"] != "none"]
    return sorted(items, key=lambda e: (-e["severity"], e["arrival_hours"] if e["arrival_hours"] is not None else math.inf))
