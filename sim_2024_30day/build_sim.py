"""FEC: build a self-contained 30-day simulation package from summer 2024.

Run on the laptop:   python build_sim.py            (default window 2024-07-19 .. 2024-08-17)
                     python build_sim.py 2024-07-08 (any other 30-day start date)
Copies (never moves) from C:\\Users\\jackf\\Fire maps into this folder (sim_2024_30day):
  fire_weather/<index>/<index>_YYYYMMDD.tif   8 CWFIS indices, 30 days, 4 km EPSG:3978
  static/fuels/                               FBP fuel types (FWI grid, 250 m, 100 m) + legend
  static/last_burn/                           NBAC year last burned as of the window start
  static/harvest/                             CanLaD year last harvested, harvests up to 2023 only
  static/infrastructure/                      all infrastructure layers
  ground_truth/                               NBAC 2024 perimeters of fires active in the window
  manifest.csv, missing_days.csv, sim_config.json, README.md
Needs only what make_burns.py needs (rasterio, numpy, shapely, pyproj).
"""
import csv, datetime as dt, json, os, shutil, sqlite3, struct, sys
import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.windows import Window
from shapely import wkb
from shapely.geometry import MultiPolygon

HERE = os.path.dirname(os.path.abspath(__file__))
FIRE = os.path.dirname(HERE)
VEG = os.path.join(FIRE, "vegetation")
START = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date(2024, 7, 19)
NDAYS = 30
END = START + dt.timedelta(days=NDAYS - 1)
DATES = [START + dt.timedelta(days=i) for i in range(NDAYS)]
IDX = ["fwi", "fdr", "isi", "bui", "dc", "ffmc", "dmc", "dsr"]
IDX_NAME = {"fwi": "Fire Weather Index", "fdr": "Fire danger rating class", "isi": "Initial Spread Index",
            "bui": "Buildup Index", "dc": "Drought Code", "ffmc": "Fine Fuel Moisture Code",
            "dmc": "Duff Moisture Code", "dsr": "Daily Severity Rating"}
manifest = []   # (relpath, category, date, bytes, source, note)


def rel(p): return os.path.relpath(p, HERE).replace("\\", "/")


def copy(src, dst, cat, date="", note=""):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    manifest.append((rel(dst), cat, date, os.path.getsize(dst), os.path.relpath(src, FIRE), note))


def add(dst, cat, date="", source="derived by build_sim.py", note=""):
    manifest.append((rel(dst), cat, date, os.path.getsize(dst), source, note))


def pdate(s):
    try: return dt.date.fromisoformat(str(s)[:10]) if s else None
    except ValueError: return None


# ---------------- 1. fire weather ----------------
missing, grids = [], {}
for ix in IDX:
    for d in DATES:
        src = os.path.join(FIRE, ix, f"{ix}_{d:%Y%m%d}.tif")
        dst = os.path.join(HERE, "fire_weather", ix, f"{ix}_{d:%Y%m%d}.tif")
        if os.path.exists(src):
            copy(src, dst, f"fire_weather/{ix}", d.isoformat())
            if ix not in grids:
                with rasterio.open(src) as r:
                    grids[ix] = dict(width=r.width, height=r.height, crs=str(r.crs), res=r.res,
                                     bounds=list(r.bounds), dtype=r.dtypes[0], nodata=r.nodata)
        else:
            missing.append([ix, d.isoformat(), "missing"])

# BUI is a closed-form function of DMC and DC (Van Wagner 1987), so a missing BUI day can be rebuilt
for m in missing:
    ix, ds = m[0], m[1]
    if ix != "bui": continue
    d = dt.date.fromisoformat(ds)
    fdmc = os.path.join(FIRE, "dmc", f"dmc_{d:%Y%m%d}.tif"); fdc = os.path.join(FIRE, "dc", f"dc_{d:%Y%m%d}.tif")
    ref = next((os.path.join(FIRE, "bui", f"bui_{(d + dt.timedelta(days=k)):%Y%m%d}.tif") for k in (-1, 1, -2, 2)
                if os.path.exists(os.path.join(FIRE, "bui", f"bui_{(d + dt.timedelta(days=k)):%Y%m%d}.tif"))), None)
    if not (os.path.exists(fdmc) and os.path.exists(fdc) and ref): continue
    with rasterio.open(fdmc) as a, rasterio.open(fdc) as b, rasterio.open(ref) as r:
        if (a.shape != b.shape or a.shape != r.shape or a.transform != r.transform): continue
        P = a.read(1, masked=True).astype("float64"); D = b.read(1, masked=True).astype("float64")
        prof = r.profile.copy()
    with np.errstate(divide="ignore", invalid="ignore"):
        den = P + 0.4 * D
        u1 = np.where(den > 0, 0.8 * P * D / den, 0.0)
        u2 = P - np.where(den > 0, 1 - 0.8 * D / den, 0.0) * (0.92 + (0.0114 * P) ** 1.7)
        U = np.where(P <= 0.4 * D, u1, u2)
    U = np.maximum(U, 0.0)
    mask = np.ma.getmaskarray(P) | np.ma.getmaskarray(D)
    nod = prof.get("nodata")
    out = np.where(mask, nod if nod is not None else 0, U).astype(prof["dtype"])
    dst = os.path.join(HERE, "fire_weather", "bui", f"bui_{d:%Y%m%d}.tif")
    with rasterio.open(dst, "w", **prof) as w:
        w.write(out, 1)
        w.update_tags(1, NOTE=f"DERIVED by build_sim.py from dmc_{d:%Y%m%d} and dc_{d:%Y%m%d} "
                              "(CWFIS file not available); Van Wagner 1987 BUI equations")
    add(dst, "fire_weather/bui", ds, f"derived from dmc_{d:%Y%m%d}.tif + dc_{d:%Y%m%d}.tif",
        "DERIVED: CWFIS had no BUI grid for this day")
    m[2] = "derived from DMC + DC (see README)"
print(f"fire weather: {sum(1 for x in manifest if x[1].startswith('fire_weather'))} files, "
      f"{len(missing)} index-days not on CWFIS", flush=True)

# ---------------- 2. fuels ----------------
for f in ["FBP_fuels_FEC_FWIgrid_EPSG3978.tif", "FBP_fuels_FEC_250m_EPSG3978.tif",
          "FBP_fuels_FEC_100m_EPSG3978.tif", "fuel_type_legend.csv", "fuel_preview.png"]:
    if os.path.exists(os.path.join(VEG, f)):
        copy(os.path.join(VEG, f), os.path.join(HERE, "static", "fuels", f), "static/fuels")
for f in ["CIFFC_standard_colours_for_FBPfueltypes.pdf", "README_CFFDRS_FBP_Fuel_Types_100m_2024_Dataset.txt"]:
    if os.path.exists(os.path.join(VEG, "raw", f)):
        copy(os.path.join(VEG, "raw", f), os.path.join(HERE, "static", "fuels", f), "static/fuels", note="documentation")
print("fuels copied", flush=True)

# ---------------- 3. NBAC: last burn as of START + ground truth ----------------
def gpkg_geom(blob):
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(blob[3] >> 1) & 7]
    return wkb.loads(bytes(blob[8 + env:]))


con = sqlite3.connect(os.path.join(VEG, "burns", "NBAC_2011_2025_FEC_EPSG3978.gpkg"))
cols = [r[1] for r in con.execute('PRAGMA table_info("nbac_burns")') if r[1] not in ("fid", "geom")]
rows = con.execute(f'select geom, {", ".join(chr(34) + c + chr(34) for c in cols)} from nbac_burns').fetchall()
con.close()
prior, truth, nodate = [], [], 0
for row in rows:
    p = dict(zip(cols, row[1:]))
    y = int(p["YEAR"])
    if y > START.year: continue
    starts = [x for x in (pdate(p.get("AG_SDATE")), pdate(p.get("HS_SDATE"))) if x]
    ends = [x for x in (pdate(p.get("AG_EDATE")), pdate(p.get("HS_EDATE"))) if x]
    s, e = (min(starts) if starts else None), (max(ends) if ends else None)
    if y < START.year:
        prior.append((gpkg_geom(row[0]), y)); continue
    # fires of the simulation year
    if e is not None and e < START:
        prior.append((gpkg_geom(row[0]), y))         # burned out before the window opened
    elif s is not None and s > END:
        continue                                     # starts after the window
    elif s is None and e is None:
        nodate += 1                                  # can't place in time; left out (counted in README)
    else:
        p["FEC_SDATE"] = s.isoformat() if s else None
        p["FEC_EDATE"] = e.isoformat() if e else None
        p["STARTED_IN_WINDOW"] = "yes" if (s is not None and s >= START) else "no (burning at window start)"
        p["ACTIVE_PAST_WINDOW"] = "yes" if (e is None or e > END) else "no"
        truth.append((p, gpkg_geom(row[0])))
print(f"NBAC: {len(prior)} pieces burned before {START}, {len(truth)} pieces active in window, "
      f"{nodate} {START.year} pieces without dates left out", flush=True)


def write_gpkg(path, table, feats, fields, descr):
    if os.path.exists(path): os.remove(path)
    from pyproj import CRS
    c = sqlite3.connect(path)
    c.execute("PRAGMA application_id = 1196444487"); c.execute("PRAGMA user_version = 10200")
    c.executescript("""
    CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
      organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT);
    CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,
      description TEXT DEFAULT '', last_change DATETIME NOT NULL, min_x DOUBLE, min_y DOUBLE, max_x DOUBLE,
      max_y DOUBLE, srs_id INTEGER);
    CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
      geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL,
      CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));""")
    c.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", [
        ("Undefined cartesian SRS", -1, "NONE", -1, "undefined", None),
        ("Undefined geographic SRS", 0, "NONE", 0, "undefined", None),
        ("WGS 84 geodetic", 4326, "EPSG", 4326, CRS.from_epsg(4326).to_wkt("WKT1_GDAL"), None),
        ("NAD83 / Canada Atlas Lambert", 3978, "EPSG", 3978, CRS.from_epsg(3978).to_wkt("WKT1_GDAL"), None)])
    types = {"YEAR": "INTEGER", "NFIREID": "INTEGER", "POLY_HA": "REAL", "ADJ_HA": "REAL", "CLIP_HA": "REAL"}
    c.execute(f'CREATE TABLE "{table}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom MULTIPOLYGON, '
              + ", ".join(f'"{f}" {types.get(f, "TEXT")}' for f in fields) + ")")
    allb, out = None, []
    for props, g in feats:
        if g.geom_type == "Polygon": g = MultiPolygon([g])
        x0, y0, x1, y1 = g.bounds
        allb = (x0, y0, x1, y1) if allb is None else (min(allb[0], x0), min(allb[1], y0), max(allb[2], x1), max(allb[3], y1))
        hdr = b"GP" + bytes([0, 0b00000011]) + struct.pack("<i", 3978) + struct.pack("<4d", x0, x1, y0, y1)
        out.append([hdr + g.wkb] + [props.get(f) for f in fields])
    c.executemany(f'INSERT INTO "{table}" (geom, {", ".join(chr(34) + f + chr(34) for f in fields)}) '
                  f'VALUES ({",".join("?" * (len(fields) + 1))})', out)
    c.execute("INSERT INTO gpkg_contents VALUES (?,?,?,?,?,?,?,?,?,?)",
              (table, "features", table, descr, dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
               *(allb or (0, 0, 0, 0)), 3978))
    c.execute("INSERT INTO gpkg_geometry_columns VALUES (?,?,?,?,?,?)", (table, "geom", "MULTIPOLYGON", 3978, 0, 0))
    c.commit(); c.close()


gt = os.path.join(HERE, "ground_truth")
os.makedirs(gt, exist_ok=True)
tfields = cols + ["FEC_SDATE", "FEC_EDATE", "STARTED_IN_WINDOW", "ACTIVE_PAST_WINDOW"]
gp = os.path.join(gt, f"nbac_{START.year}_active_{START:%Y%m%d}_{END:%Y%m%d}_EPSG3978.gpkg")
write_gpkg(gp, "nbac_active_in_window", truth, tfields,
           f"NBAC {START.year} burn perimeters of fires active {START}..{END}, clipped to AB/BC/YT/NT")
add(gp, "ground_truth", f"{START}..{END}", "vegetation/burns/NBAC_2011_2025_FEC_EPSG3978.gpkg",
    "final season perimeters (not daily progression)")
cp = os.path.join(gt, f"nbac_{START.year}_active_{START:%Y%m%d}_{END:%Y%m%d}.csv")
with open(cp, "w", newline="") as f:
    w = csv.writer(f); w.writerow(tfields)
    for p, _ in sorted(truth, key=lambda t: -(t[0].get("CLIP_HA") or 0)): w.writerow([p.get(k) for k in tfields])
add(cp, "ground_truth", f"{START}..{END}", "attributes of the gpkg above")
for f in ["NBAC_1972to2025_20260513_shp_metadata.pdf", "README_NBAC_Dataset.txt"]:
    s = os.path.join(VEG, "burns", "raw", f)
    if os.path.exists(s): copy(s, os.path.join(gt, f), "ground_truth", note="documentation")

# rasters on the 250 m fuel grid and the 4 km FWI grid
lbdir = os.path.join(HERE, "static", "last_burn"); os.makedirs(lbdir, exist_ok=True)
for tag, ref in [("250m", os.path.join(VEG, "FBP_fuels_FEC_250m_EPSG3978.tif")),
                 ("FWIgrid", os.path.join(VEG, "FBP_fuels_FEC_FWIgrid_EPSG3978.tif"))]:
    with rasterio.open(ref) as r:
        prof = r.profile.copy(); shp = (r.height, r.width); tr = r.transform
        inreg = r.read(1) != r.nodata if r.nodata is not None else np.ones(shp, bool)
    prof.update(dtype="uint16", nodata=None, compress="deflate")
    if tag == "250m": prof.update(tiled=True, blockxsize=512, blockysize=512)
    # all_touched on the coarse 4 km grid so small fires still mark their cell
    at = tag == "FWIgrid"
    lby = rasterize(sorted(prior, key=lambda t: t[1]), out_shape=shp, transform=tr, fill=0, dtype="uint16",
                    all_touched=at) if prior else np.zeros(shp, "uint16")
    lby[~inreg] = 0
    dst = os.path.join(lbdir, f"last_burn_year_asof_{START:%Y%m%d}_{tag}_EPSG3978.tif")
    with rasterio.open(dst, "w", **prof) as w:
        w.write(lby, 1)
        w.update_tags(1, DESCRIPTION=f"Most recent NBAC burn year 2011-{START.year} known on {START}; 0 = not burned "
                                     f"since 2011. {START.year} fires still burning on {START} are NOT included.")
    add(dst, "static/last_burn", f"as of {START}", "vegetation/burns/NBAC_2011_2025_FEC_EPSG3978.gpkg")
    tm = rasterize([(g, 1) for _, g in truth], out_shape=shp, transform=tr, fill=0, dtype="uint8",
                   all_touched=at) if truth else np.zeros(shp, "uint8")
    tm[~inreg] = 0
    p2 = prof.copy(); p2.update(dtype="uint8")
    dst = os.path.join(gt, f"burned_{START:%Y%m%d}_{END:%Y%m%d}_{tag}_EPSG3978.tif")
    with rasterio.open(dst, "w", **p2) as w:
        w.write(tm, 1)
        w.update_tags(1, DESCRIPTION=f"1 = inside an NBAC {START.year} perimeter of a fire active {START}..{END}")
    add(dst, "ground_truth", f"{START}..{END}", "rasterised from the ground-truth gpkg",
        "all_touched=True" if at else "cell-centre rule")
print("last burn + ground truth rasters written", flush=True)

# ---------------- 4. harvest (cutblocks), drop harvests after the year before START ----------------
hdir = os.path.join(HERE, "static", "harvest"); os.makedirs(hdir, exist_ok=True)
cut = START.year - 1
for tag in ["FWIgrid", "250m"]:
    src = os.path.join(VEG, "harvest", f"last_harvest_year_{tag}_EPSG3978.tif")
    if not os.path.exists(src): continue
    dst = os.path.join(hdir, f"last_harvest_year_to{cut}_{tag}_EPSG3978.tif")
    with rasterio.open(src) as r:
        prof = r.profile.copy(); nod = r.nodata
        try: cmap = r.colormap(1)
        except ValueError: cmap = None
        with rasterio.open(dst, "w", **prof) as w:
            for i in range(0, r.height, 2048):
                win = Window(0, i, r.width, min(2048, r.height - i))
                a = r.read(1, window=win)
                kill = a > cut
                if nod is not None: kill &= a != nod
                a[kill] = 0
                w.write(a, 1, window=win)
            if cmap: w.write_colormap(1, cmap)
            w.update_tags(1, DESCRIPTION=f"CanLaD most recent harvest year, harvests after {cut} set to 0")
    add(dst, "static/harvest", f"to {cut}", os.path.relpath(src, FIRE),
        f"harvest years > {cut} removed (CanLaD is annual)")
for f in ["_readme.txt", "legend_type.csv"]:
    s = os.path.join(VEG, "harvest", "raw", f)
    if os.path.exists(s): copy(s, os.path.join(hdir, "canlad" + f if f.startswith("_") else f), "static/harvest", note="documentation")
print("harvest written", flush=True)

# ---------------- 5. infrastructure ----------------
idir = os.path.join(FIRE, "infrastructure")
for f in sorted(os.listdir(idir)):
    if os.path.isfile(os.path.join(idir, f)):
        copy(os.path.join(idir, f), os.path.join(HERE, "static", "infrastructure", f), "static/infrastructure")
print("infrastructure copied", flush=True)

# ---------------- 6. manifest, missing days, config, README ----------------
with open(os.path.join(HERE, "missing_days.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["index", "date", "status"]); w.writerows(missing)
with open(os.path.join(HERE, "manifest.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["path", "category", "date", "bytes", "source_in_Fire_maps", "note"])
    w.writerows(manifest)
th = sum(p.get("CLIP_HA") or 0 for p, _ in truth)
started = sum(1 for p, _ in truth if p["STARTED_IN_WINDOW"] == "yes")
byreg = {}
for p, _ in truth: byreg[p.get("FEC_REGION")] = byreg.get(p.get("FEC_REGION"), 0) + (p.get("CLIP_HA") or 0)
cfg = dict(window_start=START.isoformat(), window_end=END.isoformat(), days=NDAYS, crs="EPSG:3978",
           indices=IDX, grids=grids, missing=missing, ground_truth_pieces=len(truth),
           ground_truth_started_in_window=started, ground_truth_ha=round(th),
           ground_truth_ha_by_region={k: round(v) for k, v in byreg.items()}, built=dt.datetime.now().isoformat(timespec="seconds"))
with open(os.path.join(HERE, "sim_config.json"), "w") as f: json.dump(cfg, f, indent=2, default=str)

g = grids.get("fwi", {})
miss_txt = "\n".join(f"| {a} | {b} | {c} |" for a, b, c in missing) or "| - | - | none |"
tot = sum(x[3] for x in manifest)
readme = f"""# FEC 30-day simulation package: {START:%d %b %Y} to {END:%d %b %Y}

Self-contained copy of everything needed to run and validate a 30-day burned-area simulation
over Alberta, BC, Yukon and NWT. Built by `build_sim.py` on {dt.date.today()}; nothing in
`Fire maps` was moved or changed. To use a different window run `python build_sim.py YYYY-MM-DD`
(delete the old subfolders first).

**Window:** {START} to {END} ({NDAYS} days). Chosen because it covers the Jasper fire (started
22 Jul 2024) and has only {len(missing)} missing CWFIS index-day(s) out of {NDAYS * len(IDX)}.
**CRS:** everything is EPSG:3978 (NAD83 / Canada Atlas Lambert), metres.
**Total size:** {tot / 1e6:,.0f} MB in {len(manifest)} files (see `manifest.csv` for every file, its date and source).

## Folders

| Folder | What | Grid |
|---|---|---|
| `fire_weather/<index>/` | CWFIS daily {", ".join(i.upper() for i in IDX)}, one GeoTIFF per day, `<index>_YYYYMMDD.tif` | {g.get("width")} x {g.get("height")} cells, {g.get("res")} m, nodata {g.get("nodata")} |
| `static/fuels/` | CFFDRS FBP fuel types (CWFIS 2026 edition) on the FWI grid (mode), 250 m and 100 m, plus `fuel_type_legend.csv` | FWI grid / 250 m / 100 m |
| `static/last_burn/` | NBAC most recent burn year (2011 onward) known on {START}; 0 = not burned since 2011 | 250 m and FWI grid |
| `static/harvest/` | CanLaD most recent harvest year (cutblocks), harvests after {cut} set to 0 | 250 m and FWI grid |
| `static/infrastructure/` | Roads, hospitals, food, water, gas, power, communities, region boundaries (see `README_infrastructure.md`) | vector, EPSG:4326 and EPSG:3978 |
| `ground_truth/` | NBAC {START.year} perimeters of fires active in the window (gpkg + csv), and a burned mask raster | vector + 250 m and FWI grid |

## What the values mean

All fire weather files are float32, nodata = -3.4e38 (float32 minimum), one value per cell for that day
(CWFIS daily noon-based calculation). Codes and indices are unitless CFFDRS values.

| Index | Name | Values |
|---|---|---|
| FFMC | Fine Fuel Moisture Code | 0-101; moisture of litter / fine fuels, drives ignition |
| DMC | Duff Moisture Code | 0 and up; moisture of loose organic layer (days of drying) |
| DC | Drought Code | 0 and up (often 300-800 in summer); deep organic layer / seasonal drought |
| ISI | Initial Spread Index | 0 and up; expected rate of spread (FFMC + wind) |
| BUI | Buildup Index | 0 and up; fuel available for combustion (DMC + DC) |
| FWI | Fire Weather Index | 0 and up (30+ is extreme); fire intensity (ISI + BUI) |
| DSR | Daily Severity Rating | 0 and up; 0.0272 * FWI^1.77, meant for averaging over time |
| FDR | Fire danger rating | integer class 0-4; most likely Low (0) to Extreme (4) on the CWFIS scale, confirm with CWFIS before relying on it |

Grids per index (from the first file of each index). GRID_NOTE

| Index | Cols x rows | Pixel size (m) | Bounds (xmin, ymin, xmax, ymax) |
|---|---|---|---|
GRID_ROWS

Static rasters:
- `static/fuels/FBP_fuels_*`: FBP fuel type codes, see `fuel_type_legend.csv` (e.g. 2 = C-2 boreal spruce,
  3 = C-3 mature pine, 13 = D-1/D-2 aspen, 31 = O-1a grass, 625/650/675 = M-1/M-2 mixedwood with 25/50/75 % conifer,
  101 = non-fuel, 102 = water, 105 = vegetated non-fuel). The FWI-grid version holds the most common fuel type in each 4 km cell.
- `static/last_burn/*`: calendar year of the most recent NBAC burn (2011 onward); 0 = not burned since 2011 or outside the 4 regions.
- `static/harvest/*`: calendar year of the most recent harvest (CanLaD, 1985 onward); 0 = no harvest recorded.
- `ground_truth/burned_*`: 1 = burned by a fire active in the window, 0 = not.

## Ground truth

- {len(truth)} perimeter pieces ({started} started inside the window, the rest were already burning on {START}),
  {th:,.0f} ha in total: {", ".join(f"{k} {v:,.0f} ha" for k, v in sorted(byreg.items()))}.
- "Active" means the fire's start date (earliest of NBAC AG_SDATE / HS_SDATE) is on or before {END}
  and its end date (latest of AG_EDATE / HS_EDATE) is on or after {START}. Columns `FEC_SDATE`,
  `FEC_EDATE`, `STARTED_IN_WINDOW` and `ACTIVE_PAST_WINDOW` are added to each perimeter.
- NBAC gives the **final season perimeter**, not daily growth. Fires with `ACTIVE_PAST_WINDOW = yes`
  kept growing after {END}, so their perimeter overstates what burned inside the window. Fires
  already burning on {START} include area burned before the window. Filter on these columns for a strict test.
- {nodate} {START.year} perimeter pieces have no start or end date in NBAC and were left out.
- `last_burn_year_asof_*` uses all 2011-{START.year - 1} perimeters plus {START.year} fires that had ended before
  {START}. {START.year} fires still burning on {START} are left out of it (they are in the ground truth instead).
- On the 4 km FWI grid, rasters use `all_touched` so small fires still mark their cell; the 250 m rasters use the cell-centre rule.

## Missing days

| Index | Date | Status |
|---|---|---|
{miss_txt}

CWFIS published no grid for these index-days (see `..\\missing_dates.csv`). A missing BUI day is
rebuilt from that day's DMC and DC with the standard Van Wagner (1987) BUI equations, since BUI is a
direct function of those two; the file carries a `NOTE` tag saying it is derived. All other files are
untouched copies.

## Sources

CWFIS daily fire weather grids (NRCan, OGL-Canada); CFFDRS FBP fuel types 2026 (NRCan);
NBAC 1972-2025 release 2026-05-13 (NRCan); CanLaD 1985-2025 v1.1 (NRCan); infrastructure from
Overture Maps release 2026-11-18.
"""
grid_rows = "\n".join(f"| {k.upper()} | {v['width']} x {v['height']} | {v['res'][0]:.3f} x {v['res'][1]:.3f} | "
                      f"{', '.join(f'{b:.0f}' for b in v['bounds'])} |" for k, v in grids.items())
same = len({(v["width"], v["height"], tuple(round(b, 1) for b in v["bounds"])) for v in grids.values()}) == 1
diff = [k.upper() for k, v in grids.items() if tuple(round(b, 1) for b in v["bounds"]) != tuple(round(b, 1) for b in grids["fdr" if "fdr" in grids else IDX[0]]["bounds"])]
grid_note = ("All indices share one grid." if same else
             f"The grids are NOT identical: {', '.join(diff) or 'some'} differ(s) slightly in pixel size / extent from the rest, "
             "so snap or resample to one grid before stacking.")
readme = readme.replace("GRID_ROWS", grid_rows).replace("GRID_NOTE", grid_note)
with open(os.path.join(HERE, "README.md"), "w", encoding="utf-8") as f: f.write(readme)
print(f"done: {len(manifest)} files, {tot / 1e6:,.0f} MB, window {START}..{END}")
