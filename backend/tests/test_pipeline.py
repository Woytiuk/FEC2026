from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import data_loader, map_processing
from app.main import app


@pytest.fixture(scope="module")
def client():
    db = Path(__file__).parent / "test.db"
    db.unlink(missing_ok=True)
    with TestClient(app) as c:
        yield c
    db.unlink(missing_ok=True)


def test_spread_is_bounded_and_wind_driven():
    grid = map_processing.Grid.from_config()
    rasters = data_loader.load_rasters()
    fuel = map_processing.filter_layers(grid, rasters, [])
    ign = (52.80, -118.05)
    north = map_processing.simulate_spread(grid, fuel, rasters["elevation"], ign, 40, 180, runs=10)
    south = map_processing.simulate_spread(grid, fuel, rasters["elevation"], ign, 40, 0, runs=10)
    bp = north["burn_probability"]
    assert bp.min() >= 0 and bp.max() <= 1
    r, _ = grid.cell(*ign)
    # Wind from the south pushes fire north (lower row numbers), and vice versa.
    assert bp[:r].sum() > south["burn_probability"][:r].sum()


def test_layers(client):
    body = client.get("/layers").json()
    assert len(body["communities"]["features"]) > 0
    assert len(body["roads"]["features"]) > 0


def test_simulate_and_scenarios(client):
    res = client.post("/simulate", json={"wind_speed": 40, "wind_dir": 200, "runs": 10,
                                          "ignition": {"lat": 52.80, "lon": -118.10}})
    assert res.status_code == 200
    body = res.json()
    hm = body["heatmap"]
    assert len(hm["burn_probability"]) == hm["rows"]
    assert body["impacts"]["population_at_risk"] > 0
    assert body["plan"]["evacuation_routes"]
    caps = {"buses": 20, "fire_crews": 12, "ambulances": 8, "food_water_kits": 5000}
    for k, v in body["plan"]["resources"]["remaining"].items():
        assert 0 <= v <= caps[k]

    listing = client.get("/scenarios").json()
    assert listing[0]["id"] == body["scenario_id"]
    detail = client.get(f"/scenarios/{body['scenario_id']}").json()
    assert len(detail["results"]) > 0


def test_changing_inputs_changes_output(client):
    """Case rule 5.6.3: changing inputs reruns the model with different results."""
    a = client.post("/simulate", json={"wind_dir": 200, "runs": 10}).json()
    b = client.post("/simulate", json={"wind_dir": 20, "runs": 10}).json()
    assert not np.allclose(a["heatmap"]["burn_probability"], b["heatmap"]["burn_probability"])
