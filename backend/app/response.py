"""Stage 4: Response (case part 2.3).

Evacuation routes, resource distribution, medical access and rescue triage.
Priority follows BC Wildfire Service practice (life > property > environment >
resources); the weights are team assumptions in config.yaml.
"""
from __future__ import annotations

import math

import networkx as nx

from .config import get_config
from .impact import nearest_node

PEOPLE_PER_BUS = 50
PEOPLE_PER_KIT = 1


def evacuation_routes(communities: list[dict], roads: nx.Graph, open_roads: nx.Graph) -> list[dict]:
    """Shortest open route from each at-risk community to the nearest shelter.

    Communities with the least time before fire arrives are listed (and leave) first.
    """
    shelters = [n for n in open_roads.nodes if open_roads.nodes[n]["shelter"]]
    dist, paths = nx.multi_source_dijkstra(open_roads, shelters, weight="length_km") if shelters else ({}, {})
    routes = []
    for c in communities:
        if c["impact_type"] == "none":
            continue
        node = nearest_node(roads, c["lat"], c["lon"])
        if node in dist:
            path = list(reversed(paths[node]))  # community -> shelter
            coords = [[open_roads.nodes[n]["lat"], open_roads.nodes[n]["lon"]] for n in path]
            routes.append({"community": c["name"], "shelter": path[-1], "path": path,
                           "coords": coords, "distance_km": round(dist[node], 1), "isolated": False,
                           "arrival_hours": c["arrival_hours"]})
        else:
            routes.append({"community": c["name"], "shelter": None, "path": [], "coords": [],
                           "distance_km": None, "isolated": True, "arrival_hours": c["arrival_hours"]})
    return sorted(routes, key=lambda r: r["arrival_hours"] if r["arrival_hours"] is not None else math.inf)


def _priority(entity: dict, weights: dict) -> float:
    if entity["kind"] == "community":
        # Normalised so a community of ~1000 people scores like one facility of equal severity.
        return weights["life"] * entity["severity"] * math.log1p(entity["population"]) / math.log1p(1000)
    return weights["property"] * entity["severity"]


def distribute_resources(impacts: dict, routes: list[dict], caps: dict, weights: dict) -> dict:
    """Greedy allocation by priority score until each resource cap runs out."""
    remaining = dict(caps)
    assigned: dict[str, dict] = {}
    isolated = {r["community"] for r in routes if r["isolated"]}

    comms = sorted((c for c in impacts["communities"] if c["impact_type"] != "none"),
                   key=lambda c: -_priority(c, weights))
    facs = sorted((f for f in impacts["facilities"] if f["impact_type"] != "none"),
                  key=lambda f: -_priority(f, weights))

    def give(name: str, res: str, want: int) -> None:
        n = min(want, remaining.get(res, 0))
        if n > 0:
            assigned.setdefault(name, {})[res] = assigned.get(name, {}).get(res, 0) + n
            remaining[res] -= n

    # Life first: buses for communities with a route out, kits for everyone at risk.
    for c in comms:
        if c["name"] not in isolated:
            give(c["name"], "buses", math.ceil(c["population"] / PEOPLE_PER_BUS))
        give(c["name"], "food_water_kits", c["population"] * PEOPLE_PER_KIT)

    # Medical access: ambulances where hospital access is lost or many residents are vulnerable.
    hospital_lost = any(f["type"] == "healthcare" and f["impact_type"] != "none" for f in facs)
    for c in comms:
        if hospital_lost or c["pct_over_65"] >= 0.2 or c["name"] in isolated:
            give(c["name"], "ambulances", max(1, round(c["population"] * c["pct_over_65"] / 200)))

    # Property: fire crews to the most severe facilities, then communities.
    for e in sorted(facs + comms, key=lambda e: -_priority(e, weights)):
        give(e["name"], "fire_crews", math.ceil(e["severity"] / 3))

    return {"assigned": assigned, "remaining": remaining}


def rescue_triage(communities: list[dict], routes: list[dict]) -> list[dict]:
    """Rank isolated communities by people x vulnerability x urgency."""
    isolated = {r["community"] for r in routes if r["isolated"]}
    out = []
    for c in communities:
        if c["name"] not in isolated:
            continue
        hours = c["arrival_hours"] if c["arrival_hours"] is not None else 72
        score = c["population"] * (1 + c["pct_over_65"]) / (1 + hours)
        out.append({"community": c["name"], "population": c["population"],
                    "arrival_hours": c["arrival_hours"], "score": round(score, 1)})
    return sorted(out, key=lambda x: -x["score"])


def build_plan(plan_type: str, impacts: dict, roads: nx.Graph, open_roads: nx.Graph, caps: dict) -> dict:
    cfg = get_config()
    weights = {**cfg["tier_weights"], **cfg["plans"].get(plan_type, cfg["plans"]["people_first"])}
    routes = evacuation_routes(impacts["communities"], roads, open_roads)
    resources = distribute_resources(impacts, routes, caps, weights)
    triage = rescue_triage(impacts["communities"], routes)
    return {"plan_type": plan_type, "weights": weights, "evacuation_routes": routes,
            "resources": resources, "rescue_triage": triage}
