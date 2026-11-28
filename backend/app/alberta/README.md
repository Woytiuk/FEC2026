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

The focus is **risk analysis for each area**. No fire arrival time is predicted.

| Output | How |
|---|---|
| **EWFI** per cell per day | `FWI × vegetation density × vegetation flammability − water_penalty × proximity to water`, floored at 0. FWI is the CWFIS daily grid resampled to 1 km. |
| Flammability (0–1) | FBP head fire intensity (spread rate × fuel burned, incl. crown fuel) at reference weather (ISI 10, BUI 80, FFMC 90), divided by the most intense Alberta fuel type. C-2 spruce 1.0, C-4 pine 0.98, 75 % conifer mixedwood 0.63, C-3 0.25, grass 0.08, green aspen 0.01. |
| Vegetation density (0–1) | Per fuel type from the NRCan stand descriptions (`alberta.density`). |
| Proximity to water (0–1) | 1 at the shore, falling to 0 at 2 km, from the water class of the fuel map. |
| Burn likelihood (0–1) | Logistic regression trained on the 30 days (EWFI, ISI, BUI, fuel, water, years since burn/harvest → was the cell burned by a 2024 fire). Spatial-block cross-validated AUC ≈ 0.63, so it is one input among several. |
| **Area hazard** (0–100) per cell per day | Weighted: fire proximity 0.40, fire weather (EWFI/30) 0.30, burn likelihood 0.18, fuel 0.12. Fire proximity weights nearby fires much more: `exp(-km / 10)`, so 1.0 at the fire, 0.61 at 5 km, 0.37 at 10 km, 0.14 at 20 km, 0 past 30 km. |
| **Exposure** (0–1) per cell | People within 10 km (log scale) and hospitals within 10 km. Hospitals are StatCan ODHF (144 Alberta hospitals with coordinates), the same file and filter the front end uses. |
| **Area risk** (0–100) per cell per day | `hazard × (0.3 + 0.7 × exposure)`: remote forest still shows, places with people rank higher. |
| **Community risk score** (0–100) | Weighted sum of 7 factors, each 0–1: fire proximity 0.40 (same nearby-fire decay as above), fire weather 0.15, burn likelihood 0.12, fuel 0.08, exposure 0.09, evacuation difficulty 0.08, medical access 0.08. Factors: fire proximity, fire weather, burn likelihood, fuel, exposure (population), evacuation difficulty (1 / road exits), medical access (km to hospital). Returns the factors, the raw values behind them and the top 3 drivers. |
| **Warnings** | Evacuation Order: active fire within 5 km. Evacuation Alert: active fire within 20 km, or risk ≥ 60. Advisory: risk ≥ 35. |
| **Escape routes** | Dijkstra on OSM motorway–tertiary roads, travel time from class speeds. Roads within 2 km of an active fire or through hazard ≥ 80 are closed (except within 3 km of the town leaving). Destinations: towns/cities with a hospital within 10 km, no fire within 30 km and no Alert/Order. If every road out is closed, the least-bad routes are returned with status `only_through_closed_roads` and the closed km on each. |

All weights and thresholds are in `config.yaml` under `alberta:`.

## API (all under `/ab`, see `/docs`)

| Route | Returns |
|---|---|
| `GET /ab/meta` | Dates, grid, bounds, layer legends, tile URL template, thresholds and weights |
| `GET /ab/tiles/{layer}/{date}/{z}/{x}/{y}.png` | Map tile. Daily layers: `risk`, `hazard`, `ewfi`, `fwi`, `fdr`, `burn_prob`. Static layers (date `static`): `exposure`, `flammability`, `density`, `water_prox` |
| `GET /ab/cell?lat&lon&date` | Every value of one cell (click popup) |
| `GET /ab/areas/summary?date&top` | Share of Alberta in each risk band, and the highest-risk 10 km blocks with the communities in them |
| `GET /ab/communities?date&min_level&min_risk` | GeoJSON points with risk score, factors, top drivers, raw values, warning |
| `GET /ab/communities/{id}?date` | One community plus its 30-day score/warning timeline |
| `GET /ab/warnings?date&min_level=alert` | Warnings sorted Order → Alert → Advisory, then by risk, plus counts |
| `GET /ab/routes/{community_id}?date` (or `&scenario_id`) | GeoJSON route lines: destination, minutes, km, road names, max hazard crossed, closest fire, closed km |
| `GET /ab/fires?date` | 2024 NBAC perimeters burning that day |
| `GET /ab/hospitals` | Hospitals (GeoJSON) |
| `GET /ab/model` | Burn-likelihood model coefficients and validation |
| `POST /ab/scenario` `{date, weather_scale, new_fires: [{lat, lon, radius_km}]}` | What-if: rescored area risk (tiles), community scores and warnings vs the real day, and a `scenario_id` for routes |

Leaflet example:

```js
L.tileLayer(`${API}/ab/tiles/risk/2024-07-22/{z}/{x}/{y}.png`, { opacity: 0.7 }).addTo(map);
```

## Known limits (say these on the slides)

- Fires are placed using NBAC **end-of-season** perimeters on every day they were burning, so
  fire extent on a given day is overstated. 105 small Alberta fires have no end date; they are
  treated as burning for 7 days. Prescribed burns are left out.
- The fuel map is the 2026 edition (after the 2024 fires). Inside 2024 perimeters the fuel of
  the nearest unburned cell is used instead.
- CWFIS published a blank fire danger (FDR) grid for 2024-07-20 (shown as no data).
- Roads are Alberta only. Jasper on 22 July has only routes through closed road inside Alberta
  (Hwy 16 east runs through the fire), which matches what happened: evacuees went west into BC.
- Risk weights and warning thresholds are team assumptions, not calibrated.
- Community populations are missing for 70 % of places; defaults by kind are used and flagged
  `population_estimated`.
