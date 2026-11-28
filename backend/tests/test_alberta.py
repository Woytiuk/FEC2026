"""Unit tests for the Alberta grid outputs, on small synthetic arrays (no sim data needed)."""
import math

import numpy as np

from app.alberta import fbp, risk, spread, tiles


def test_flammability_ranks_conifer_above_grass_and_aspen():
    t = fbp.flammability_table({"isi": 10, "bui": 80, "ffmc": 90}, fmc=110, curing_pct=70)
    assert max(t.values()) == 1.0
    assert t[2] > t[31] > t[13]          # C-2 spruce > O-1a grass > green aspen
    assert t[675] > t[650] > t[625]      # mixedwood: more conifer, more flammable


def test_ros_increases_with_isi():
    assert fbp.ros("C-2", 20, 80) > fbp.ros("C-2", 5, 80) > 0


def _static(n=30, fuel_code=2):
    return {f"fuel_frac_{fuel_code}": np.ones((n, n), np.float32)}


def test_arrival_spreads_and_stops_at_water():
    n = 30
    st = _static(n)
    st["fuel_frac_2"][:, 15] = 0.0  # a river across the grid
    ros = spread.ros_grid(st, np.full((n, n), 15.0), np.full((n, n), 80.0), np.full((n, n), 90.0))
    src = np.zeros((n, n), bool)
    src[15, 2] = True
    arr = spread.arrival_hours(ros, src, cell_m=1000, horizon_h=1000)
    assert arr[15, 2] == 0
    assert 0 < arr[15, 5] < arr[15, 10] < math.inf
    assert np.isinf(arr[:, 16:]).all()   # nothing crosses the river


def _comm(**kw):
    return {"id": 1, "row": 10, "col": 10, "population": 2000, "road_exits": 2, "hospital_km": 20} | kw


def _day(arrival_h):
    n = 21
    return {"ewfi": np.full((n, n), 5.0), "fdr": np.full((n, n), 1.0),
            "arrival": np.full((n, n), arrival_h, np.float32), "burn_prob": np.full((n, n), 0.2)}


def test_warning_tiers():
    st = {"flammability": np.full((21, 21), 0.5), "density": np.full((21, 21), 0.8)}
    lvl = lambda h: risk.assess([_comm()], _day(h), st, 1000)[0]["warning_level"]  # noqa: E731
    assert lvl(0) == "order"
    assert lvl(10) == "order"
    assert lvl(30) == "alert"
    assert lvl(math.inf) == "none"


def test_risk_score_rises_as_fire_nears():
    st = {"flammability": np.full((21, 21), 0.5), "density": np.full((21, 21), 0.8)}
    far = risk.assess([_comm()], _day(math.inf), st, 1000)[0]
    near = risk.assess([_comm()], _day(6), st, 1000)[0]
    assert 0 <= far["risk_score"] < near["risk_score"] <= 100
    assert set(near["factors"]) == {"fire_proximity", "burn_likelihood", "fire_weather", "fuel", "exposure",
                                    "evacuation_difficulty", "medical_access"}


def test_colorize_transparent_for_nodata_and_beyond_horizon():
    a = np.array([[np.nan, 0.0], [10.0, np.inf]], np.float32)
    rgba = tiles.colorize(a, tiles.LAYERS["arrival"])
    assert rgba[0, 0, 3] == 0 and rgba[1, 1, 3] == 0
    assert rgba[0, 1, 3] == 255 and rgba[1, 0, 3] == 255
