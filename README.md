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
| `data_loader.py` | 1. Data: seeds SQLite, builds rasters and the road graph |
| `map_processing.py` | 2. Map processing (case 2.1): layer filtering, Monte Carlo cellular-automaton spread, POIs |
| `impact.py` | 3. Impact analysis (case 2.2): road cuts, direct/indirect impacts, severity 0 to 10 |
| `response.py` | 4. Response (case 2.3): evacuation routes, resource allocation, medical access, rescue triage |
| `pipeline.py` | Chains stages 1 to 4 for one run |
| `main.py` | FastAPI routes |

Routes: `GET /layers`, `POST /simulate`, `GET /scenarios`, `GET /scenarios/{id}`, `GET /health`.

`POST /simulate` body (all optional): `wind_speed` (km/h), `wind_dir` (degrees the wind blows from),
`ignition` (`{lat, lon}`), `caps` (`buses`, `fire_crews`, `ambulances`, `food_water_kits`),
`plan_type` (`people_first`, `infrastructure_first`, `wind_shift`), `runs`, `seed`.

Thresholds, resource caps and priority weights are in `backend/config.yaml`.

Run tests: `cd backend && .venv/bin/python -m pytest`

**Placeholder data:** communities, facilities, roads, fuel and elevation are hand-entered approximations
of the Jasper area so the pipeline runs end to end. Replace the loaders in `data_loader.py` with the real
sources (CWFIS, NRCan FBP fuels, CDEM, CNFDB, ODHF, OpenStreetMap, 2021 Census) listed in `ARCHITECTURE.md`.