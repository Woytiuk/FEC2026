"""Unit tests for the Alberta grid outputs, on small synthetic arrays (no sim data needed)."""
import math

import numpy as np

from app.alberta import area, fbp, risk, tiles


def test_flammability_ranks_conifer_above_grass_and_aspen():
    t = fbp.flammability_table({"isi": 10, "bui": 80, "ffmc": 90}, fmc=110, curing_pct=70)
    assert max(t.values()) == 1.0
    assert t[2] > t[31] > t[13]          # C-2 spruce > O-1a grass > green aspen
    assert t[675] > t[650] > t[625]      # mixedwood: more conifer, more flammable


def test_area_hazard_and_exposure():
    n = 21
    st = {"flammability": np.full((n, n), 0.8, np.float32), "density": np.full((n, n), 0.8, np.float32)}
    mask = np.ones((n, n), bool)
    far = area.hazard(np.full((n, n), 20.0), np.full((n, n), 0.5), st, np.full((n, n), np.inf), mask)
    near = area.hazard(np.full((n, n), 20.0), np.full((n, n), 0.5), st, np.zeros((n, n)), mask)
    assert 0 < far.mean() < near.mean() <= 100
    exp = area.exposure_grid((n, n), 1000, [(10, 10, 50000)], [(10, 10)])
    assert exp[10, 10] > exp[0, 0] >= 0 and exp.max() <= 1
    assert (area.risk(near, exp) <= near + 1e-4).all()


def test_nearby_fires_weigh_more():
    p = area.fire_proximity(np.array([0, 5, 10, 20, 29, 31, np.inf]))
    assert p[0] == 1.0
    assert 0.55 < p[1] < 0.65 and 0.30 < p[2] < 0.40   # steep drop near the fire
    assert p[1] - p[2] > p[3] - p[4]                     # 5 -> 10 km matters more than 20 -> 29 km
    assert 0 < p[4] < 0.01 and p[5] == 0 and p[6] == 0   # eases to 0, no step at 30 km


def test_exposure_fades_without_a_ring():
    n = 41
    exp = area.exposure_grid((n, n), 1000, [(20, 20, 50000)], [])
    assert np.abs(np.diff(exp[20])).max() < 0.2


def test_risk_colours_follow_warning_tiers_near_fires():
    f = area.warning_floor(np.array([0, 4.9, 10, 20, 27.5, 40, np.inf]))
    assert f[0] == 100 and f[1] >= 80          # Order red within 5 km
    assert 60 <= f[2] < 80 and f[3] == 60     # Alert orange within 20 km
    assert 0 < f[4] < 60 and f[5] == 0 and f[6] == 0
    assert np.all(np.diff(f[:6]) <= 0)        # steps down with distance, no jumps up
    r = area.risk(np.full(3, 10.0), np.zeros(3), np.array([1.0, 12.0, np.inf]))
    assert r[0] >= 80 and 60 <= r[1] < 80 and r[2] < 35


def _comm(**kw):
    return {"id": 1, "row": 10, "col": 10, "population": 2000, "road_exits": 2, "hospital_km": 20} | kw


def _day(fire_km, ewfi=5.0):
    n = 21
    return {"ewfi": np.full((n, n), ewfi), "fdr": np.full((n, n), 1.0), "burn_prob": np.full((n, n), 0.2),
            "fire_dist_km": np.full((n, n), fire_km, np.float32), "hazard": np.full((n, n), 30.0),
            "risk": np.full((n, n), 20.0)}


ST = {"flammability": np.full((21, 21), 0.5), "density": np.full((21, 21), 0.8)}


def test_warning_tiers_from_fire_distance():
    lvl = lambda km: risk.assess([_comm()], _day(km), ST, 1000)[0]["warning_level"]  # noqa: E731
    assert lvl(0) == "order"
    assert lvl(4) == "order"
    assert lvl(15) == "alert"
    assert lvl(math.inf) == "none"


def test_high_risk_without_fire_gives_advisory():
    st = {"flammability": np.full((21, 21), 1.0), "density": np.full((21, 21), 1.0)}
    day = _day(math.inf, ewfi=30.0) | {"burn_prob": np.full((21, 21), 1.0)}
    a = risk.assess([_comm(road_exits=1, hospital_km=100)], day, st, 1000)[0]
    assert a["risk_score"] >= 35 and a["warning_level"] in ("advisory", "alert")


def test_risk_score_rises_as_fire_nears():
    far = risk.assess([_comm()], _day(math.inf), ST, 1000)[0]
    near = risk.assess([_comm()], _day(3), ST, 1000)[0]
    assert 0 <= far["risk_score"] < near["risk_score"] <= 100
    assert set(near["factors"]) == {"fire_proximity", "burn_likelihood", "fire_weather", "fuel", "exposure",
                                    "evacuation_difficulty", "medical_access"}
    assert near["top_factors"][0] == "fire_proximity"


def test_colorize_transparent_for_nodata():
    a = np.array([[np.nan, 0.0], [50.0, 100.0]], np.float32)
    rgba = tiles.colorize(a, tiles.LAYERS["risk"])
    assert rgba[0, 0, 3] == 0
    assert (rgba[0, 1:, 3] == 255).all() and (rgba[1, :, 3] == 255).all()
