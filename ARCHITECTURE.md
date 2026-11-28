# Architecture: Canadian Wildfire Risk & Response System

FEC 2026 Programming, Disaster Risk Assessment. Regions: British Columbia, Alberta, Saskatchewan, Yukon and Northwest Territories (codes `bc`, `ab`, `sk`, `yt`, `nt`). Every table and processed file is keyed by region, and a simulation runs over an area of interest inside one region.

The system is a five-stage pipeline. Each stage reads the previous stage's output, so the case's three required parts (2.1 spread, 2.2 infrastructure, 2.3 response) chain together in code, not just on slides.

```
 ┌──────────────┐   ┌────────────────┐   ┌──────────────────┐   ┌──────────────────┐   ┌──────────────┐
 │ 1. Data      │──▶│ 2. Map         │──▶│ 3. Impact        │──▶│ 4. Response      │──▶│ 5. Front end │
 │              │   │    Processing  │   │    Analysis      │   │                  │   │              │
 │ WF index     │   │ Heatmap        │   │ At-risk          │   │ Evacuation routes│   │ Map          │
 │ Vegetation   │   │ Filtering data │   │   communities    │   │ Distribution of  │   │ Warnings     │
 │ Topography   │   │   layers       │   │ At-risk infra:   │   │   resources      │   │ Insights:    │
 │ Clear burns  │   │ POIs           │   │   food & water   │   │ Medical access   │   │  suggested   │
 │ Infrastructure│  │                │   │   healthcare     │   │ Rescue triage    │   │  responses,  │
 │              │   │                │   │   roads          │   │                  │   │  resource    │
 │              │   │                │   │   power/energy   │   │                  │   │  distribution│
 │              │   │                │   │   farming        │   │                  │   │              │
 └──────────────┘   └────────────────┘   └──────────────────┘   └──────────────────┘   └──────────────┘
   Python + SQLite     Python (numpy,        Python (geopandas)     Python (networkx,       React + Vite
                       rasterio)             Case part 2.2          scipy/PuLP)             on Node,
                       Case part 2.1                                Case part 2.3           react-leaflet
```

Stages 1–4 run in the Python back end behind one FastAPI endpoint. Stage 5 is the React app, which only displays results.

## Tech stack

| Layer | Technology |
| --- | --- |
| Front end | React + Vite (Node.js), `react-leaflet`, `recharts`, `axios` |
| API | Python 3.11+, FastAPI, `uvicorn` |
| Processing | `numpy`, `rasterio`, `geopandas`, `shapely`, `osmnx`, `networkx`, `scipy` / `PuLP` |
| Database | SQLite via SQLAlchemy (PostgreSQL + PostGIS optional) |
| Tests | `pytest` (back end), optional `vitest` (front end) |

## Stage 1: Data

Collects and stores raw inputs. `data_loader.py` has two halves:

- **Ingest** (`ingest_weather`, `ingest_fuel_and_elevation`, `ingest_burn_history`, `ingest_communities`, `ingest_facilities`, `ingest_roads`): one function per source. Each reads raw files from `data/raw/`, clips them to a region and writes to SQLite (vector data, with a `region` column) or `data/processed/<region>/`. These are stubs until data acquisition is done.
- **Load** (`load_*`): what the pipeline calls. Reads only from SQLite and `data/processed/<region>/`, so the model never depends on how data was acquired. Raises `DataNotAvailable` if a region hasn't been ingested; the API turns that into a 409.

Processed files per region: `rasters.npz` (`fuel` 0–1, `elevation` m, same shape), `rasters.json` (their lat/lon extent), `roads.json` (nodes with lat, lon and a shelter flag, plus edges).

| Input | Source | Stored as |
| --- | --- | --- |
| WF index (Fire Weather Index, wind, temperature, humidity) | CWFIS Datamart, Environment Canada MSC GeoMet API | `weather` table |
| Vegetation (fuel type) | NRCan FBP Fuel Types 2024, 30 m | GeoTIFF |
| Topography (elevation, slope) | Canadian Digital Elevation Model / HRDEM | GeoTIFF |
| Clear burns (past fire scars and cleared areas that act as firebreaks) | Canadian National Fire Database polygons | `burn_history` table |
| Infrastructure | StatCan ODHF (hospitals), OpenStreetMap (roads, water, food, power, farms), 2021 Census (population) | `facilities`, `communities` tables; `roads.json` |

## Stage 2: Map Processing (case part 2.1)

Turns raw layers into a common grid and predicts spread.

- **Filtering data layers:** build a grid over the area of interest (default 1 km cells, capped at `max_cells` in config), resample every raster onto it; non-fuel cells (water, rock) stay at 0 and clear-burn areas get a lower fuel load.
- **Heatmap:** cellular-automaton spread model, run many times (Monte Carlo). Each cell's chance of igniting a neighbour = fuel factor × wind factor × slope factor. Output: burn probability (0–1) and hours until fire arrives for each cell.
- **POIs:** attach each facility and community to its grid cell so later stages can look up its burn probability and arrival time.

Output → `burn_probability` grid, `arrival_hours` grid, POIs with risk values.

## Stage 3: Impact Analysis (case part 2.2)

- **At-risk communities:** population in cells above a burn-probability threshold, weighted by vulnerability (e.g. share of residents over 65).
- **At-risk infrastructure**, grouped by type: food & water, healthcare, roads, power/energy, farming.
  - **Direct impact:** the facility's cell burns. Severity depends on building material (wood frame high, masonry medium, concrete/steel lower).
  - **Indirect impact:** the facility doesn't burn but loses road access, power or water supply. Example: a cut road isolates a hospital.
- Output: a severity score (0–10) per facility and community, plus whether the impact is direct or indirect.

## Stage 4: Response (case part 2.3)

Uses Stage 3 results and resource caps from `config.yaml`.

- **Evacuation routes:** remove road edges in burned or soon-to-burn cells, then use Dijkstra/A* to reach the nearest safe shelter. Communities with the least time to spare leave first.
- **Distribution of resources:** buses, crews and food/water allocated by priority score, until caps run out.
- **Medical access:** ambulances and medical teams sent to communities that lose hospital access or have high vulnerability.
- **Rescue triage:** rank isolated areas (no safe route) by people × vulnerability × urgency.
- Priority order follows BC Wildfire Service practice: life first, then property, then environment, then resources. Tier weights are an assumption set in config.
- Produces 2–3 alternative plans (e.g. people-first, infrastructure-first, wind-shift scenario) saved to the `scenarios` and `results` tables.

## Stage 5: Front End

React app calling the API.

- **Map:** Leaflet layers for the burn-probability heatmap, facilities colour-coded by severity, and evacuation routes.
- **Warnings:** list of communities and facilities sorted by severity and time until fire arrives.
- **Insights:** suggested responses and how resources are distributed, with a side-by-side comparison of the alternative plans.
- **Controls:** wind speed/direction, ignition point and resource caps. Changing them reruns the model, which proves case rule 5.6.3.

## API

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/regions` | The five regions and how much of each one's data has been ingested |
| GET | `/layers/{region}` | Base data for a region: facilities, communities, roads, shelters (GeoJSON); empty layers if not ingested |
| POST | `/simulate` | Body: `region` and `ignition` (required), `aoi` area of interest inside the region, `cell_km`, wind (defaults to latest weather), resource caps, plan type. Runs stages 1–4, saves to DB, returns heatmap, impacts and plan. 409 if data isn't loaded, 422 for bad inputs |
| GET | `/scenarios?region=` | Past runs for comparing plans |
| GET | `/scenarios/{id}` | One run with its per-entity results |

A whole province at 1 km is too many cells to simulate, so the front end should always send an `aoi` around the ignition point.

## Database (SQLite)

| Table | Key columns |
| --- | --- |
| `communities` | id, region, name, lat, lon, population, pct_over_65 |
| `facilities` | id, region, name, type (food_water / healthcare / road / power / farming), lat, lon, material |
| `weather` | region, station, lat, lon, timestamp, wind_speed, wind_dir, temp, rh, fwi |
| `burn_history` | id, region, year, geometry (WKT) |
| `scenarios` | id, region, created_at, inputs (JSON), plan_type |
| `results` | scenario_id, entity_id, burn_prob, arrival_hours, severity, impact_type, assigned_resources |

## Repo layout

```
FEC2026/
  backend/
    app/main.py            # FastAPI routes
    app/db.py              # SQLAlchemy models
    app/config.py          # loads config.yaml, data paths
    app/data_loader.py     # Stage 1 (ingest stubs + loaders)
    app/map_processing.py  # Stage 2
    app/impact.py          # Stage 3
    app/response.py        # Stage 4
    app/pipeline.py        # chains stages 1-4
    config.yaml            # regions, grid, thresholds, resource caps, tier weights
    tests/
  frontend/                # Stage 5 (React + Vite)
    src/components/Map.jsx, Warnings.jsx, Insights.jsx, Controls.jsx
  data/raw/  data/processed/<region>/
  ARCHITECTURE.md
  README.md                # how to run, assumptions, data credits
```

## Assumptions and limits

- No ember spotting across firebreaks; wind is constant over each run.
- OpenStreetMap may be missing some facilities.
- Material vulnerability and tier weights are team assumptions, set in config so judges can change them.
- The spread constants (`base_spread_prob`, wind and slope factors) are uncalibrated until real fire data is loaded; calibrate against past fires in each region.
- Region bounding boxes are approximate extents; data is clipped to real boundaries at ingest.
