"""Chains stages 1-4 for one simulation run."""
from __future__ import annotations

import numpy as np
from sqlalchemy.orm import Session

from . import data_loader, impact, map_processing, response
from .config import get_config
from .db import BurnHistory, Community, Facility


def load_entities(session: Session) -> tuple[list[dict], list[dict]]:
    comms = [{"id": c.id, "name": c.name, "lat": c.lat, "lon": c.lon, "population": c.population,
              "pct_over_65": c.pct_over_65} for c in session.query(Community).all()]
    facs = [{"id": f.id, "name": f.name, "type": f.type, "lat": f.lat, "lon": f.lon,
             "material": f.material} for f in session.query(Facility).all()]
    return comms, facs


def run(session: Session, wind_speed: float, wind_dir: float, ignition: tuple[float, float],
        caps: dict, plan_type: str, runs: int | None = None, seed: int | None = 0) -> dict:
    if plan_type == "wind_shift":  # same fire, wind swings 90 degrees
        wind_dir = (wind_dir + 90) % 360

    # Stage 1
    comms, facs = load_entities(session)
    roads = data_loader.load_road_graph()
    rasters = data_loader.load_rasters()
    burns = [b.geometry for b in session.query(BurnHistory).all()]

    # Stage 2
    grid = map_processing.Grid.from_config()
    fuel = map_processing.filter_layers(grid, rasters, burns)
    spread = map_processing.simulate_spread(grid, fuel, rasters["elevation"], ignition,
                                            wind_speed, wind_dir, runs=runs, seed=seed)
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
        "inputs": {"wind_speed": wind_speed, "wind_dir": wind_dir, "ignition": list(ignition),
                   "caps": caps, "plan_type": plan_type},
        "impacts": impacts,
        "warnings": impact.sort_warnings(impacts),
        "roads_cut": [list(e) for e in cut],
        "plan": plan,
    }


def default_caps() -> dict:
    return dict(get_config()["resources"])
