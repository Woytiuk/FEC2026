"""Chains stages 1-4 for one simulation run in any configured region."""
from __future__ import annotations

import numpy as np
from sqlalchemy.orm import Session

from . import data_loader, impact, map_processing, response
from .config import get_config, get_region


class InvalidRequest(ValueError):
    pass


def resolve_aoi(region: str, aoi: dict | None) -> dict:
    """Area of interest: the given box (must sit inside the region) or the whole region."""
    r = get_region(region)
    box = {k: r[k] for k in ("lat_min", "lat_max", "lon_min", "lon_max")}
    if aoi is None:
        return box
    if aoi["lat_min"] >= aoi["lat_max"] or aoi["lon_min"] >= aoi["lon_max"]:
        raise InvalidRequest("area of interest has min >= max")
    if (aoi["lat_min"] < box["lat_min"] or aoi["lat_max"] > box["lat_max"]
            or aoi["lon_min"] < box["lon_min"] or aoi["lon_max"] > box["lon_max"]):
        raise InvalidRequest(f"area of interest is outside region '{region}'")
    return aoi


def run(session: Session, region: str, ignition: tuple[float, float], caps: dict, plan_type: str,
        wind_speed: float | None = None, wind_dir: float | None = None, aoi: dict | None = None,
        cell_km: float | None = None, runs: int | None = None, seed: int | None = 0) -> dict:
    # Stage 1: everything comes from the loaders; raises DataNotAvailable if not ingested.
    bbox = resolve_aoi(region, aoi)
    try:
        grid = map_processing.Grid.from_bbox(bbox, cell_km)
    except ValueError as e:
        raise InvalidRequest(str(e)) from e
    if not grid.contains(*ignition):
        raise InvalidRequest("ignition point is outside the area of interest")

    if wind_speed is None or wind_dir is None:
        w = data_loader.latest_weather(session, region)
        if w is None:
            raise InvalidRequest(f"no weather loaded for '{region}': pass wind_speed and wind_dir")
        wind_speed = w["wind_speed"] if wind_speed is None else wind_speed
        wind_dir = w["wind_dir"] if wind_dir is None else wind_dir
    if plan_type == "wind_shift":  # same fire, wind swings 90 degrees
        wind_dir = (wind_dir + 90) % 360

    comms = data_loader.load_communities(session, region, bbox)
    facs = data_loader.load_facilities(session, region, bbox)
    roads = data_loader.load_road_graph(region)
    rasters = data_loader.load_rasters(region)
    burns = data_loader.load_burn_history(session, region)

    # Stage 2
    fuel, elevation = map_processing.filter_layers(grid, rasters, burns)
    spread = map_processing.simulate_spread(grid, fuel, elevation, ignition, wind_speed, wind_dir,
                                            runs=runs, seed=seed)
    comms = map_processing.attach_pois(grid, comms, spread)
    facs = map_processing.attach_pois(grid, facs, spread)

    # Stage 3
    open_roads, cut = impact.cut_roads(grid, roads, spread)
    impacts = impact.assess(comms, facs, roads, open_roads)

    # Stage 4
    plan = response.build_plan(plan_type, impacts, roads, open_roads, caps)

    arrival = spread["arrival_hours"]
    return {
        "heatmap": {
            "bounds": grid.bounds(), "rows": grid.rows, "cols": grid.cols,
            "burn_probability": np.round(spread["burn_probability"], 3).tolist(),
            "arrival_hours": [[None if np.isinf(v) else round(float(v), 1) for v in row] for row in arrival],
        },
        "inputs": {"region": region, "aoi": bbox, "cell_km": cell_km, "wind_speed": wind_speed,
                   "wind_dir": wind_dir, "ignition": list(ignition), "caps": caps, "plan_type": plan_type},
        "impacts": impacts,
        "warnings": impact.sort_warnings(impacts),
        "roads_cut": [list(e) for e in cut],
        "plan": plan,
    }


def default_caps() -> dict:
    return dict(get_config()["resources"])
