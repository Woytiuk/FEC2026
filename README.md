# FEC 2026

## First-Time Setup

### Set up the backend (Python FastAPI)
```
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Set up the frontend (React)
```
cd frontend
npm install
```


## Run the App
Every time you want to start it, in two terminals:
```
cd backend && source .venv/bin/activate && uvicorn app.main:app --reload
```
```
cd frontend
npm run dev
```
API docs (try `/simulate` in the browser): http://localhost:8000/docs

## Backend

See `ARCHITECTURE.md` for the full design. The pipeline lives in `backend/app/`:

| File | Stage |
| --- | --- |
| `data_loader.py` | 1. Data: `ingest_*` stubs (one per source, to fill in) and `load_*` readers the pipeline uses |
| `map_processing.py` | 2. Map processing (case 2.1): layer filtering, Monte Carlo cellular-automaton spread, POIs |
| `impact.py` | 3. Impact analysis (case 2.2): road cuts, direct/indirect impacts, severity 0 to 10 |
| `response.py` | 4. Response (case 2.3): evacuation routes, resource allocation, medical access, rescue triage |
| `pipeline.py` | Chains stages 1 to 4 for one run |
| `main.py` | FastAPI routes |

Regions: BC, AB, SK, Yukon and NWT (codes `bc`, `ab`, `sk`, `yt`, `nt`), set in `backend/config.yaml`
along with thresholds, resource caps and priority weights.

Routes: `GET /regions` (with what data each has loaded), `GET /layers/{region}`, `POST /simulate`,
`GET /scenarios?region=`, `GET /scenarios/{id}`, `GET /health`.

`POST /simulate` body: `region` and `ignition` (`{lat, lon}`) are required. Optional: `aoi`
(`{lat_min, lat_max, lon_min, lon_max}` inside the region; a whole province at 1 km is too big, so pass one),
`cell_km`, `wind_speed` (km/h) and `wind_dir` (degrees the wind blows from; default to the latest weather
row), `caps` (`buses`, `fire_crews`, `ambulances`, `food_water_kits`), `plan_type` (`people_first`,
`infrastructure_first`, `wind_shift`), `runs`, `seed`. Returns 409 if the region's data isn't loaded yet.

Run tests: `cd backend && .venv/bin/python -m pytest` (they use a small synthetic test-only fixture).

**No data is loaded yet.** Each source has an `ingest_*` stub in `data_loader.py` saying where its data
comes from and where it must be written (SQLite tables with a `region` column, plus
`data/processed/<region>/rasters.npz`, `rasters.json` and `roads.json`; formats are in the module docstring).