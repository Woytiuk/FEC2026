"""Build every Alberta output from the 30-day sim package, once, ahead of serving.

    cd backend && .venv/bin/python -m app.alberta.build --sim-dir ../../sim_2024_30day

Writes data/processed/ab/grid/ (see grid.py) and fills the ab_communities and
ab_community_days tables in SQLite. Takes a few minutes.
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import reproject
from rasterio.windows import from_bounds
from scipy.ndimage import distance_transform_edt
from scipy.spatial import cKDTree

from ..config import REPO_DIR, get_config
from ..db import SessionLocal, init_db
from . import area, fbp, infra, model, risk
from .grid import grid_dir
from .tables import AbCommunity, AbCommunityDay

WEATHER = {"fwi": Resampling.bilinear, "isi": Resampling.bilinear, "bui": Resampling.bilinear,
           "ffmc": Resampling.bilinear, "fdr": Resampling.nearest}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


class Builder:
    def __init__(self, sim: Path, out: Path):
        self.sim, self.out = sim, out
        self.cfg = get_config()["alberta"]
        self.cell = float(self.cfg["cell_m"])
        self.sim_cfg = json.loads((sim / "sim_config.json").read_text())
        start = np.datetime64(self.sim_cfg["window_start"])
        self.dates = [str(start + np.timedelta64(i, "D")) for i in range(self.sim_cfg["days"])]

    # ------------------------------------------------------------ grid
    def make_grid(self):
        self.boundary = infra.alberta_boundary(self.sim)
        xmin, ymin, xmax, ymax = self.boundary.bounds
        c = self.cell
        xmin, ymin = np.floor(xmin / c) * c, np.floor(ymin / c) * c
        xmax, ymax = np.ceil(xmax / c) * c, np.ceil(ymax / c) * c
        self.cols, self.rows = int((xmax - xmin) / c), int((ymax - ymin) / c)
        self.transform = from_origin(xmin, ymax, c, c)
        self.bounds = (xmin, ymin, xmax, ymax)
        self.mask = rasterize([(self.boundary, 1)], out_shape=(self.rows, self.cols),
                              transform=self.transform, dtype="uint8").astype(bool)
        log(f"grid {self.rows} x {self.cols} cells of {c:.0f} m, {self.mask.sum():,} inside Alberta")

    def warp(self, src, resampling, src_transform=None, src_nodata=None) -> np.ndarray:
        dst = np.full((self.rows, self.cols), np.nan, dtype=np.float32)
        if isinstance(src, np.ndarray):
            reproject(src, dst, src_transform=src_transform, src_crs="EPSG:3978", src_nodata=src_nodata,
                      dst_transform=self.transform, dst_crs="EPSG:3978", dst_nodata=np.nan, resampling=resampling)
        else:
            with rasterio.open(src) as r:
                a = r.read(1).astype(np.float32)
                a[a < -1e30] = np.nan
                reproject(a, dst, src_transform=r.transform, src_crs=r.crs, src_nodata=np.nan,
                          dst_transform=self.transform, dst_crs="EPSG:3978", dst_nodata=np.nan,
                          resampling=resampling)
        return dst

    # ------------------------------------------------------------ static layers
    def static_layers(self):
        cfg = self.cfg
        st = {"mask": self.mask.astype(np.uint8)}
        pad = 5000
        with rasterio.open(self.sim / "static/fuels/FBP_fuels_FEC_250m_EPSG3978.tif") as r:
            xmin, ymin, xmax, ymax = self.bounds
            win = from_bounds(xmin - pad, ymin - pad, xmax + pad, ymax + pad, r.transform).round_offsets().round_lengths()
            codes = r.read(1, window=win, boundless=True, fill_value=65535)
            wt = r.window_transform(win)
        log(f"fuel window {codes.shape} at 250 m")
        flam_tab = fbp.flammability_table(cfg["flammability_reference"], cfg["foliar_moisture"], cfg["grass_curing"])
        lut_f = np.zeros(65536, np.float32)
        lut_d = np.zeros(65536, np.float32)
        for code, (fuel, _pc) in fbp.FUEL_CODES.items():
            lut_f[code] = flam_tab[code]
            lut_d[code] = cfg["density"][fuel]
        st["flammability"] = self.warp(lut_f[codes], Resampling.average, wt)
        st["density"] = self.warp(lut_d[codes], Resampling.average, wt)
        for code in fbp.FUEL_CODES:
            st[f"fuel_frac_{code}"] = np.nan_to_num(self.warp((codes == code).astype(np.float32), Resampling.average, wt))
        water = codes == fbp.WATER_CODE
        dist = distance_transform_edt(~water).astype(np.float32) * 250.0
        d1 = self.warp(dist, Resampling.average, wt)
        st["water_dist_m"] = d1
        st["water_prox"] = np.clip(1 - d1 / cfg["ewfi"]["water_fade_m"], 0, 1).astype(np.float32)
        st["water_frac"] = self.warp(water.astype(np.float32), Resampling.average, wt)
        del codes, water, dist

        year = int(self.dates[0][:4])
        for key, path in (("since_burn", "static/last_burn/last_burn_year_asof_20240719_250m_EPSG3978.tif"),
                          ("since_harvest", "static/harvest/last_harvest_year_to2023_250m_EPSG3978.tif")):
            with rasterio.open(self.sim / path) as r:
                a = r.read(1).astype(np.float32)
                dst = np.zeros((self.rows, self.cols), np.float32)
                reproject(a, dst, src_transform=r.transform, src_crs=r.crs, dst_transform=self.transform,
                          dst_crs="EPSG:3978", resampling=Resampling.max)
            st[key] = np.where(dst > 0, year - dst, 99).astype(np.float32)

        # Ground truth fractions from the perimeters, on a 250 m sub-grid of this grid
        fires = gpd.read_file(self.sim / "ground_truth/nbac_2024_active_20240719_20240817_EPSG3978.gpkg")
        # Alberta wildfires only: prescribed burns are left out.
        fires = fires[(fires["FEC_REGION"] == "AB") & (fires["PRESCRIBED"].fillna("") != "true")].reset_index(drop=True)
        self.fires = fires
        k = 4
        fine_t = from_origin(self.bounds[0], self.bounds[3], self.cell / k, self.cell / k)
        for key, sel in (("burned_frac", fires["STARTED_IN_WINDOW"].str.startswith("yes")),
                         ("prefire_burned", ~fires["STARTED_IN_WINDOW"].str.startswith("yes"))):
            geoms = list(fires[sel].geometry)
            fine = rasterize([(g, 1) for g in geoms], out_shape=(self.rows * k, self.cols * k),
                             transform=fine_t, dtype="uint8") if geoms else np.zeros((self.rows * k, self.cols * k), np.uint8)
            st[key] = fine.reshape(self.rows, k, self.cols, k).mean(axis=(1, 3)).astype(np.float32)
        # The fuel map is the 2026 edition, so cells that burned in 2024 already show post-fire
        # fuel. Give those cells the fuel of the nearest cell outside any 2024 perimeter, as a
        # stand-in for the pre-fire forest (otherwise burned areas look non-flammable).
        burned24 = (st["burned_frac"] + st["prefire_burned"]) >= 0.5
        st["fuel_filled_2024"] = burned24.astype(np.uint8)
        if burned24.any():
            _, (ri, ci) = distance_transform_edt(burned24, return_indices=True)
            fill_keys = ["flammability", "density"] + [k for k in st if k.startswith("fuel_frac_")]
            for key in fill_keys:
                st[key][burned24] = st[key][ri[burned24], ci[burned24]]
        for key in ("flammability", "density", "water_prox"):
            st[key][~self.mask] = np.nan
        self.static = st
        self.flam_tab = flam_tab
        log("static layers done")

    def fire_cells(self):
        """Cells of each Alberta fire (all_touched so small fires still mark a cell)."""
        self.fire_cell_idx = []
        for g in self.fires.geometry:
            m = rasterize([(g, 1)], out_shape=(self.rows, self.cols), transform=self.transform,
                          dtype="uint8", all_touched=True)
            self.fire_cell_idx.append(np.flatnonzero(m))
        f = self.fires
        # 105 of the Alberta pieces have no end date in NBAC; all are small (< 260 ha), so they
        # are treated as burning for `missing_end_days` after their start.
        extra = np.timedelta64(int(self.cfg["fires"].get("missing_end_days", 7)), "D")

        def end_of(r):
            e = str(r.FEC_EDATE)[:10]
            return e if e[:2] == "20" else str(np.datetime64(str(r.FEC_SDATE)[:10]) + extra)

        self.fire_meta = [{"id": int(i), "nfireid": str(r.NFIREID), "gid": str(r.GID), "start": str(r.FEC_SDATE)[:10],
                           "end": end_of(r), "end_estimated": str(r.FEC_EDATE)[:2] != "20",
                           "cause": r.FIRECAUS, "final_ha": round(float(r.CLIP_HA or 0)),
                           "started_in_window": str(r.STARTED_IN_WINDOW).startswith("yes"),
                           "active_past_window": str(r.ACTIVE_PAST_WINDOW).startswith("yes")}
                          for i, r in enumerate(f.itertuples())]
        ll = f.to_crs("EPSG:4326").copy()
        ll["geometry"] = ll.geometry.simplify(0.002)
        feats = []
        for meta, g in zip(self.fire_meta, ll.geometry):
            feats.append({"type": "Feature", "geometry": json.loads(gpd.GeoSeries([g]).to_json())["features"][0]["geometry"],
                          "properties": meta})
        (self.out / "fires.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))

    def active_fires(self, date: str) -> list[int]:
        return [m["id"] for m in self.fire_meta if m["start"] <= date <= m["end"]]

    # ------------------------------------------------------------ daily layers
    def daily_layers(self):
        n = len(self.dates)
        self.daily = {v: np.full((n, self.rows, self.cols), np.nan, np.float32) for v in (*WEATHER, "ewfi")}
        e = self.cfg["ewfi"]
        fd = self.static["flammability"] * self.static["density"]
        self.bad_fdr_days = []
        for i, d in enumerate(self.dates):
            ds = d.replace("-", "")
            for v, rs in WEATHER.items():
                a = self.warp(self.sim / f"fire_weather/{v}/{v}_{ds}.tif", rs)
                a[~self.mask] = np.nan
                if v == "fdr" and np.nanmax(a) == np.nanmin(a):
                    # CWFIS published a blank FDR grid for this day (2024-07-20 is all 0)
                    self.bad_fdr_days.append(d)
                    a[:] = np.nan
                self.daily[v][i] = a
            ewfi = self.daily["fwi"][i] * fd - e["water_penalty"] * self.static["water_prox"]
            self.daily["ewfi"][i] = np.maximum(ewfi, e["floor"])
        log("daily fire weather and EWFI done")

    def fires_daily(self):
        """Distance (km) from every cell to the nearest fire burning that day, and which fire."""
        n = len(self.dates)
        self.fire_id = np.full((n, self.rows, self.cols), -1, np.int16)
        self.fire_dist = np.full((n, self.rows, self.cols), np.inf, np.float32)
        for i, d in enumerate(self.dates):
            src = np.zeros(self.rows * self.cols, bool)
            label = np.full(self.rows * self.cols, -1, np.int16)
            for fid in self.active_fires(d):
                src[self.fire_cell_idx[fid]] = True
                label[self.fire_cell_idx[fid]] = fid
            src = src.reshape(self.rows, self.cols)
            if src.any():
                dist, (ri, ci) = distance_transform_edt(~src, return_indices=True)
                self.fire_dist[i] = dist * self.cell / 1000
                self.fire_id[i] = label.reshape(self.rows, self.cols)[ri, ci]
        log("active fire distances done")

    # ------------------------------------------------------------ model
    def train_model(self):
        daily = {k: self.daily[k] for k in ("ewfi", "isi", "bui", "fwi")}
        st = dict(self.static)
        label = self.cfg.get("model", {}).get("label", "all_2024_fires")
        if label == "all_2024_fires":
            st["burned_frac"] = self.static["burned_frac"] + self.static["prefire_burned"]
            st["prefire_burned"] = np.zeros_like(self.static["prefire_burned"])
        m = model.train(st, daily, self.mask, self.cell)
        m["label"] = ("cell >= 50% inside any 2024 NBAC Alberta perimeter active in the window"
                      if label == "all_2024_fires" else m["label"])
        m["flammability_table"] = {str(k): v for k, v in self.flam_tab.items()}
        (self.out / "model.json").write_text(json.dumps(m, indent=2))
        log(f"model spatial-CV AUC {m['spatial_cv_auc_mean']} ({m['positive_cells']} burned cells)")
        self.model = m
        self.bp = np.stack([model.predict(m, self.static, {k: self.daily[k][i] for k in daily}, self.mask)
                            for i in range(len(self.dates))])

    # ------------------------------------------------------------ infrastructure
    def infrastructure(self):
        hosp = infra.load_hospitals(self.sim)
        comm = infra.load_communities(self.sim, hosp)
        roads = infra.load_roads(self.sim, self.boundary)
        g = infra.build_road_graph(roads)
        mid = (g["node_xy"][g["u"]] + g["node_xy"][g["v"]]) / 2
        col, row = ~self.transform * (mid[:, 0], mid[:, 1])
        row, col = np.clip(np.floor(row).astype(int), 0, self.rows - 1), np.clip(np.floor(col).astype(int), 0, self.cols - 1)
        g["edge_cell"] = (row * self.cols + col).astype(np.int32)
        with open(self.out / "roads.pkl", "wb") as f:
            pickle.dump(g, f)
        self.hosp = hosp
        hosp[["name", "facility_type", "lat", "lon"]].to_json(self.out / "hospitals.json", orient="records")
        log(f"roads: {len(g['node_xy']):,} nodes, {len(g['u']):,} edges; {len(comm)} communities, {len(hosp)} hospitals")

        tree = cKDTree(g["node_xy"])
        dn, ni = tree.query(comm[["x", "y"]].values)
        col, row = ~self.transform * (comm["x"].values, comm["y"].values)
        comm["row"], comm["col"] = np.floor(row).astype(int), np.floor(col).astype(int)
        comm["road_node"] = np.where(dn <= 5000, ni, -1)
        comm["road_node_km"] = dn / 1000
        comm["road_exits"] = [infra.road_exits(g, x, y) if n >= 0 else 0
                              for x, y, n in zip(comm["x"], comm["y"], comm["road_node"])]
        comm = comm[(comm["row"] >= 0) & (comm["row"] < self.rows) & (comm["col"] >= 0) & (comm["col"] < self.cols)]
        self.comm = comm.reset_index(drop=True)

    # ------------------------------------------------------------ area risk
    def area_risk(self):
        def rc(x, y):
            col, row = ~self.transform * (np.asarray(x), np.asarray(y))
            return np.floor(row).astype(int), np.floor(col).astype(int)
        hr, hc = rc(self.hosp["x"].values, self.hosp["y"].values)
        self.static["exposure"] = area.exposure_grid(
            (self.rows, self.cols), self.cell,
            list(zip(self.comm["row"], self.comm["col"], self.comm["population"])), list(zip(hr, hc)))
        self.static["exposure"][~self.mask] = np.nan
        n = len(self.dates)
        self.hazard = np.empty((n, self.rows, self.cols), np.float32)
        self.risk = np.empty((n, self.rows, self.cols), np.float32)
        for i in range(n):
            self.hazard[i] = area.hazard(self.daily["ewfi"][i], self.bp[i], self.static, self.fire_dist[i], self.mask)
            self.risk[i] = area.risk(self.hazard[i], self.static["exposure"], self.fire_dist[i])
        log("area hazard and risk done")

    # ------------------------------------------------------------ save
    def save(self):
        out = self.out
        np.savez(out / "static.npz", **self.static)
        for v, a in self.daily.items():
            np.save(out / f"daily_{v}.npy", a.astype(np.float16))
        np.save(out / "hazard.npy", self.hazard.astype(np.float16))
        np.save(out / "risk.npy", self.risk.astype(np.float16))
        np.save(out / "burn_prob.npy", self.bp.astype(np.float16))
        np.save(out / "fire_id.npy", self.fire_id)
        np.save(out / "fire_dist_km.npy", self.fire_dist.astype(np.float16))
        from pyproj import Transformer
        t = Transformer.from_crs("EPSG:3978", "EPSG:4326", always_xy=True)
        xmin, ymin, xmax, ymax = self.bounds
        lon, lat = t.transform([xmin, xmin, xmax, xmax], [ymin, ymax, ymin, ymax])
        meta = {"cell_m": self.cell, "crs": "EPSG:3978", "shape": [self.rows, self.cols],
                "transform": list(self.transform)[:6], "bounds_3978": list(self.bounds),
                "bounds_latlon": {"lat_min": min(lat), "lat_max": max(lat), "lon_min": min(lon), "lon_max": max(lon)},
                "dates": self.dates, "cells_in_alberta": int(self.mask.sum()),
                "fires": self.fire_meta, "blank_fdr_days": self.bad_fdr_days, "sim_window": [self.dates[0], self.dates[-1]]}
        (out / "grid.json").write_text(json.dumps(meta, indent=1))
        log("arrays saved")

    def save_db(self):
        from ..db import engine
        AbCommunityDay.__table__.drop(engine, checkfirst=True)  # schema may have changed
        AbCommunity.__table__.drop(engine, checkfirst=True)
        init_db()
        fire_names = {m["id"]: f"{m['nfireid']} (started {m['start']})" for m in self.fire_meta}
        with SessionLocal() as s:
            s.query(AbCommunityDay).delete()
            s.query(AbCommunity).delete()
            rows = []
            for i, c in self.comm.iterrows():
                rows.append(AbCommunity(id=i + 1, source_id=str(c.source_id), name=c["name"], kind=c.kind,
                                        lat=float(c.lat), lon=float(c.lon), population=int(c.population),
                                        population_estimated=bool(c.population_estimated),
                                        hospital_km=float(c.hospital_km), nearest_hospital=c.nearest_hospital,
                                        road_exits=int(c.road_exits),
                                        road_node=int(c.road_node) if c.road_node >= 0 else None,
                                        road_node_km=float(c.road_node_km), row=int(c.row), col=int(c.col)))
            s.add_all(rows)
            s.flush()
            comms = [{"id": r.id, "row": r.row, "col": r.col, "population": r.population,
                      "road_exits": r.road_exits, "hospital_km": r.hospital_km} for r in rows]
            for i, d in enumerate(self.dates):
                day = {"ewfi": self.daily["ewfi"][i], "fdr": self.daily["fdr"][i], "burn_prob": self.bp[i],
                       "hazard": self.hazard[i], "risk": self.risk[i],
                       "fire_id": self.fire_id[i], "fire_dist_km": self.fire_dist[i]}
                for a in risk.assess(comms, day, self.static, self.cell, fire_names):
                    s.add(AbCommunityDay(community_id=a["community_id"], date=d, risk_score=a["risk_score"],
                                         factors={"factors": a["factors"], "top_factors": a["top_factors"], "raw": a["raw"]},
                                         warning_level=a["warning_level"], warning_reason=a["warning_reason"],
                                         nearest_fire_km=a["nearest_fire_km"], nearest_fire=a["nearest_fire"]))
            s.commit()
        log(f"database: {len(rows)} communities x {len(self.dates)} days")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sim-dir", default=os.environ.get("WILDFIRE_SIM_DIR"))
    args = ap.parse_args()
    sim = Path(args.sim_dir or (REPO_DIR / get_config()["alberta"]["sim_dir"])).expanduser().resolve()
    if not (sim / "sim_config.json").exists():
        raise SystemExit(f"no sim package at {sim} (expected sim_config.json); pass --sim-dir")
    out = grid_dir()
    out.mkdir(parents=True, exist_ok=True)
    b = Builder(sim, out)
    log(f"building from {sim} -> {out}")
    b.make_grid()
    b.static_layers()
    b.fire_cells()
    b.daily_layers()
    b.fires_daily()
    b.train_model()
    b.infrastructure()
    b.area_risk()
    b.save()
    b.save_db()
    log("done")


if __name__ == "__main__":
    main()
