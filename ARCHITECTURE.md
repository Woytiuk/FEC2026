# Architecture: Canadian Wildfire Risk & Response System

FEC 2026 Programming, Disaster Risk Assessment. Region: Jasper, Alberta (2024 fire) unless the team changes it.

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

Collects and stores raw inputs. Loaded once by `data_loader.py`, clipped to the study area, and saved to SQLite (vector data) or `data/processed/` (rasters).

| Input | Source | Stored as |
| --- | --- | --- |
| WF index (Fire Weather Index, wind, temperature, humidity) | CWFIS Datamart, Environment Canada MSC GeoMet API | `weather` table |
| Vegetation (fuel type) | NRCan FBP Fuel Types 2024, 30 m | GeoTIFF |
| Topography (elevation, slope) | Canadian Digital Elevation Model / HRDEM | GeoTIFF |
| Clear burns (past fire scars and cleared areas that act as firebreaks) | Canadian National Fire Database polygons | `burn_history` table |
| Infrastructure | StatCan ODHF (hospitals), OpenStreetMap (roads, water, food, power, farms), 2021 Census (population) | `facilities`, `communities` tables; road graph file |

## Stage 2: Map Processing (case part 2.1)

Turns raw layers into a common grid and predicts spread.

- **Filtering data layers:** clip and resample every raster to the same grid (e.g. 100 m cells); drop non-fuel cells (water, rock) and lower the fuel load of clear-burn areas.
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
| GET | `/layers` | Base data: facilities, communities, roads (GeoJSON) |
| POST | `/simulate` | Body: wind, ignition point, resource caps, plan type. Runs stages 2–4, saves to DB, returns heatmap, impacts and plan |
| GET | `/scenarios` | Past runs for comparing plans |

## Database (SQLite)

| Table | Key columns |
| --- | --- |
| `communities` | id, name, lat, lon, population, pct_over_65 |
| `facilities` | id, name, type (food_water / healthcare / road / power / farming), lat, lon, material |
| `weather` | timestamp, wind_speed, wind_dir, temp, rh, fwi |
| `burn_history` | id, year, geometry (WKT) |
| `scenarios` | id, created_at, inputs (JSON), plan_type |
| `results` | scenario_id, entity_id, burn_prob, arrival_hours, severity, impact_type, assigned_resources |

## Repo layout

```
wildfire-risk/
  backend/
    app/main.py            # FastAPI routes
    app/db.py              # SQLAlchemy models
    app/data_loader.py     # Stage 1
    app/map_processing.py  # Stage 2
    app/impact.py          # Stage 3
    app/response.py        # Stage 4
    config.yaml            # thresholds, resource caps, tier weights
    tests/
  web/                     # Stage 5 (React + Vite)
    src/components/Map.jsx, Warnings.jsx, Insights.jsx, Controls.jsx
  data/raw/  data/processed/
  ARCHITECTURE.md
  README.md                # how to run, assumptions, data credits
```

## Assumptions and limits

- No ember spotting across firebreaks; wind is constant over each run.
- OpenStreetMap may be missing some facilities.
- Material vulnerability and tier weights are team assumptions, set in config so judges can change them.
