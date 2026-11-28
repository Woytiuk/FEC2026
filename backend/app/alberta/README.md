# Alberta outputs for the front end

All of this is built from the 30-day sim package (`sim_2024_30day`, 19 Jul – 17 Aug 2024,
which includes the Jasper fire) onto a **1 km × 1 km (100 ha) grid** over Alberta
(1,340 × 780 cells, 639,817 inside the province, EPSG:3978).

## Run it

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.alberta.build --sim-dir /path/to/sim_2024_30day   # ~1 min
.venv/bin/uvicorn app.main:app --reload                                   # http://localhost:8000/docs
```

The build writes `data/processed/ab/grid/` (about 0.5 GB, git-ignored) and the
`ab_communities` / `ab_community_days` tables in `data/wildfire.db`. Every assumption is in
`config.yaml` under `alberta:`; change a number and rebuild.

## What is computed

| Output | How |
|---|---|
| **EWFI** per cell per day | `FWI × vegetation density × vegetation flammability − water_penalty × proximity to water`, floored at 0. FWI is the CWFIS daily grid resampled to 1 km. |
| Flammability (0–1) | FBP head fire intensity (spread rate × fuel burned, incl. crown fuel) at reference weather (ISI 10, BUI 80, FFMC 90), divided by the most intense Alberta fuel type. C-2 spruce 1.0, C-4 pine 0.98, 75 % conifer mixedwood 0.63, C-3 0.25, grass 0.08, green aspen 0.01. Averaged over the 250 m fuel map in each 1 km cell. |
| Vegetation density (0–1) | Per fuel type from the NRCan stand descriptions (`alberta.density`). |
| Proximity to water (0–1) | 1 at the shore, falling to 0 at 2 km, from the water class of the fuel map. |
| **Fire arrival hours** | Minimum travel time across the grid from the cells of fires burning that day, using each cell's FBP rate of spread (mix of its fuels, that day's ISI/BUI/FFMC). Water and non-fuel cells are firebreaks. Spread happens ~8 h a day. No wind direction or slope. |
| **Burn likelihood** (0–1) | Logistic regression trained on the 30 days (EWFI, ISI, BUI, fuel, water, years since burn/harvest → was the cell burned by a 2024 fire). Spatial-block cross-validated AUC ≈ 0.63: weak, use as a background layer, not for warnings. |
| **Community risk score** (0–100) | Weighted sum of 7 factors, each 0–1: fire proximity, burn likelihood, fire weather, fuel, exposure (population), evacuation difficulty (1 / road exits), medical access (km to hospital). Weights in `alberta.risk_weights`. |
| **Warnings** | Evacuation Order: fire within 12 h (or already there). Evacuation Alert: within 48 h. Advisory: CWFIS danger class Extreme or EWFI ≥ 15 within 2 km. |
| **Escape routes** | Dijkstra on OSM motorway–tertiary roads (600k nodes), travel time from class speeds. Roads in cells fire reaches within 6 h are closed (except within 3 km of the town leaving). Destinations: towns/cities with a hospital within 10 km and no fire expected within 72 h. Returns the fastest route plus alternatives to other towns. |

## API (all under `/ab`, see `/docs`)

| Route | Returns |
|---|---|
| `GET /ab/meta` | Dates, grid, bounds, layer legends, tile URL template, thresholds and weights |
| `GET /ab/tiles/{layer}/{date}/{z}/{x}/{y}.png` | Map tile. Layers: `ewfi`, `fwi`, `fdr`, `burn_prob`, `arrival` (by date), `flammability`, `density`, `water_prox` (use `static` as the date) |
| `GET /ab/cell?lat&lon&date` | Every value of one cell (click popup) |
| `GET /ab/communities?date&min_level&min_risk` | GeoJSON points with risk score, factors, raw values, warning |
| `GET /ab/communities/{id}?date` | One community plus its 30-day score/warning timeline |
| `GET /ab/warnings?date&min_level=alert` | Warnings sorted Order → Alert → Advisory, soonest fire first, plus counts |
| `GET /ab/routes/{community_id}?date` (or `&scenario_id`) | GeoJSON route lines: destination, minutes, km, road names, how close the fire gets |
| `GET /ab/fires?date` | 2024 NBAC perimeters burning that day |
| `GET /ab/hospitals` | Hospitals (GeoJSON) |
| `GET /ab/model` | Model coefficients and validation |
| `POST /ab/simulate` `{lat, lon, date, horizon_hours, weather_scale}` | What-if ignition: arrival tiles, threatened communities with warnings, `scenario_id` for routes |

Leaflet example:

```js
L.tileLayer(`${API}/ab/tiles/ewfi/2024-07-22/{z}/{x}/{y}.png`, { opacity: 0.7 }).addTo(map);
```

## Known limits (say these on the slides)

- Fires are placed using NBAC **end-of-season** perimeters on every day they were burning, so
  fire extent on a given day is overstated. 105 small Alberta fires have no end date; they are
  treated as burning for 7 days. Prescribed burns are left out.
- The fuel map is the 2026 edition (after the 2024 fires). Inside 2024 perimeters the fuel of
  the nearest unburned cell is used instead.
- CWFIS published a blank fire danger (FDR) grid for 2024-07-20; that day's advisories use EWFI only.
- No wind direction or slope, so spread is the same in all directions. Spread speed is not
  calibrated yet (`burning_hours_per_day`).
- Roads are Alberta only. Jasper on 22 July has no safe route inside Alberta (Hwy 16 east runs
  through the fire), which matches what happened: evacuees went west into BC.
- Community populations are missing for 70 % of places; defaults by kind are used and flagged
  `population_estimated`.
