"""Tests run on a small synthetic fixture written to a temp folder. It is test-only
data (a toy grid of uniform fuel and flat terrain), not a model of any real place."""
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import data_loader, map_processing
from app.db import Community, Facility, SessionLocal, init_db
from app.main import app

REGION = "ab"
AOI = {"lat_min": 55.0, "lat_max": 55.5, "lon_min": -115.0, "lon_max": -114.2}
IGNITION = {"lat": 55.1, "lon": -114.6}


def write_fixture():
    init_db()
    d = data_loader.processed_dir(REGION)
    d.mkdir(parents=True, exist_ok=True)
    np.savez(d / "rasters.npz", fuel=np.full((60, 60), 0.8), elevation=np.full((60, 60), 600.0))
    (d / "rasters.json").write_text(json.dumps(AOI))
    nodes = [
        {"id": "a", "lat": 55.15, "lon": -114.6, "shelter": False},
        {"id": "b", "lat": 55.30, "lon": -114.6, "shelter": False},
        {"id": "safe_n", "lat": 55.48, "lon": -114.6, "shelter": True},
        {"id": "safe_w", "lat": 55.15, "lon": -114.98, "shelter": True},
    ]
    edges = [{"from": "a", "to": "b"}, {"from": "b", "to": "safe_n"}, {"from": "a", "to": "safe_w"}]
    (d / "roads.json").write_text(json.dumps({"nodes": nodes, "edges": edges}))
    with SessionLocal() as s:
        s.add_all([
            Community(region=REGION, name="Test town A", lat=55.15, lon=-114.6, population=3000, pct_over_65=0.2),
            Community(region=REGION, name="Test town B", lat=55.30, lon=-114.6, population=800, pct_over_65=0.1),
            Facility(region=REGION, name="Test clinic", type="healthcare", lat=55.16, lon=-114.61, material="wood"),
        ])
        s.commit()


@pytest.fixture(scope="module")
def client():
    write_fixture()
    with TestClient(app) as c:
        yield c


def sim(client, **kw):
    body = {"region": REGION, "aoi": AOI, "ignition": IGNITION, "wind_speed": 40, "wind_dir": 180, "runs": 10, **kw}
    return client.post("/simulate", json=body)


def test_spread_is_bounded_and_wind_driven():
    grid = map_processing.Grid.from_bbox(AOI)
    fuel, elev = np.full((grid.rows, grid.cols), 0.8), np.zeros((grid.rows, grid.cols))
    ign = (55.25, -114.6)
    north = map_processing.simulate_spread(grid, fuel, elev, ign, 40, 180, runs=10)
    south = map_processing.simulate_spread(grid, fuel, elev, ign, 40, 0, runs=10)
    bp = north["burn_probability"]
    assert bp.min() >= 0 and bp.max() <= 1
    r, _ = grid.cell(*ign)
    # Wind from the south pushes fire north (lower row numbers), and vice versa.
    assert bp[:r].sum() > south["burn_probability"][:r].sum()


def test_regions_lists_all_five(client):
    codes = {r["code"] for r in client.get("/regions").json()}
    assert codes == {"bc", "ab", "sk", "yt", "nt"}


def test_region_without_data_returns_409(client):
    res = client.post("/simulate", json={"region": "yt", "ignition": {"lat": 61.0, "lon": -135.0},
                                         "aoi": {"lat_min": 60.5, "lat_max": 61.5, "lon_min": -136, "lon_max": -134},
                                         "wind_speed": 20, "wind_dir": 180})
    assert res.status_code == 409


def test_bad_inputs_return_422(client):
    assert sim(client, ignition={"lat": 50.0, "lon": -114.6}).status_code == 422  # outside aoi
    assert sim(client, aoi=None).status_code == 422  # whole province at 1 km is too many cells


def test_layers(client):
    body = client.get(f"/layers/{REGION}").json()
    assert len(body["communities"]["features"]) == 2
    assert len(body["roads"]["features"]) == 3
    assert client.get("/layers/xx").status_code == 404


def test_simulate_and_scenarios(client):
    res = sim(client)
    assert res.status_code == 200, res.text
    body = res.json()
    hm = body["heatmap"]
    assert len(hm["burn_probability"]) == hm["rows"]
    assert body["impacts"]["population_at_risk"] > 0
    assert body["plan"]["evacuation_routes"]
    caps = {"buses": 20, "fire_crews": 12, "ambulances": 8, "food_water_kits": 5000}
    for k, v in body["plan"]["resources"]["remaining"].items():
        assert 0 <= v <= caps[k]

    listing = client.get("/scenarios", params={"region": REGION}).json()
    assert listing[0]["id"] == body["scenario_id"]
    detail = client.get(f"/scenarios/{body['scenario_id']}").json()
    assert len(detail["results"]) == 3


def test_changing_inputs_changes_output(client):
    """Case rule 5.6.3: changing inputs reruns the model with different results."""
    a = sim(client, wind_dir=180).json()
    b = sim(client, wind_dir=0).json()
    assert not np.allclose(a["heatmap"]["burn_probability"], b["heatmap"]["burn_probability"])
