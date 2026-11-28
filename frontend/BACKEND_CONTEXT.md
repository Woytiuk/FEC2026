# Backend context for the front end

What the backend gives you, and how to show it in the React + Leaflet app. Covers Alberta only.
The data is a 30-day replay of **19 Jul – 17 Aug 2024**, which includes the Jasper fire (started 22 Jul).

Backend code: `backend/app/alberta/` (its `README.md` has the modelling details).
Weights and thresholds: `backend/config.yaml` under `alberta:`.

---

## 1. Run the backend

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt      # first time only
.venv/bin/python -m app.alberta.build --sim-dir ~/Downloads/sim_2024_30day   # first time / after config changes, ~1 min
.venv/bin/uvicorn app.main:app --reload
```

- Base URL: `http://localhost:8000`. Interactive docs: `http://localhost:8000/docs`.
- CORS already allows the Vite dev server (`http://localhost:5173`).
- If the build hasn't been run, `/ab/*` endpoints return **409** with a message saying so.

```js
const API = "http://localhost:8000";
```

---

## 2. Concepts in one minute

- **Date**: every daily endpoint takes `date=YYYY-MM-DD`. Get the list from `GET /ab/meta` → `dates` (30 days). A date slider over these is the main control.
- **Grid**: Alberta is split into 1 km × 1 km cells (100 hectares). Grid layers arrive as **image tiles**, not data.
- **Area risk (0–100)**: per cell, per day. `hazard` (how likely and how bad a fire would be there) × `exposure` (people and hospitals within 10 km).
- **Community risk score (0–100)**: per town, per day, from 7 factors (each 0–1, higher = worse):

| Factor key | Meaning (for labels/tooltips) | Weight |
|---|---|---|
| `fire_proximity` | How close the nearest active fire is (1 = at the town, 0 = 30 km+) | 0.25 |
| `fire_weather` | EWFI around the town (fire weather adjusted for vegetation and water) | 0.20 |
| `burn_likelihood` | Model estimate that the area burns | 0.15 |
| `fuel` | How much flammable vegetation is around | 0.10 |
| `exposure` | Population size | 0.10 |
| `evacuation_difficulty` | Few road exits = harder to leave | 0.10 |
| `medical_access` | Distance to the nearest hospital | 0.10 |

- **Warning levels** (Alberta Emergency Alert wording):

| `warning_level` | `warning_label` | Trigger | Suggested colour |
|---|---|---|---|
| `order` | Evacuation Order | Active fire within 5 km | red `#d73027` |
| `alert` | Evacuation Alert | Active fire within 20 km, or risk ≥ 60 | orange `#fc8d59` |
| `advisory` | Advisory | Risk ≥ 35 | yellow `#fee08b` |
| `none` | No warning | | grey / no marker |

Each warning has a human-readable `warning_reason` ("Active fire 6 km away", "Risk score 44"). Show it as-is.

---

## 3. Map setup

The current `MapView.jsx` centres on New Brunswick (`[45.96, -66.64]`). For Alberta use:

```jsx
<MapContainer center={[54.5, -115]} zoom={5} className="map">
```

---

## 4. Grid views (tile layers)

```jsx
import { TileLayer } from "react-leaflet";

<TileLayer
  key={`${layer}-${date}`}                       // force reload when date/layer changes
  url={`${API}/ab/tiles/${layer}/${date}/{z}/{x}/{y}.png`}
  opacity={0.7}
/>
```

| `layer` | What it shows | `date` to use |
|---|---|---|
| `risk` | **Area risk** 0–100 (main view) | a sim date |
| `hazard` | Area hazard 0–100 (ignores people) | a sim date |
| `ewfi` | EWFI fire weather index | a sim date |
| `fwi` | Raw CWFIS Fire Weather Index | a sim date |
| `fdr` | CWFIS fire danger class 0 Low – 4 Extreme | a sim date (2024-07-20 is blank in the source) |
| `burn_prob` | Burn likelihood 0–1 | a sim date |
| `exposure` | People + hospitals nearby 0–1 | the word `static` |
| `flammability` | Vegetation flammability 0–1 | `static` |
| `density` | Vegetation density 0–1 | `static` |
| `water_prox` | Closeness to water 0–1 | `static` |

Outside Alberta, and where there's no data, tiles are transparent.

**Legends**: `GET /ab/meta` → `layers[]`, each with `title`, `units`, `discrete`, and `stops: [{value, color}]`. Build a gradient legend from the stops instead of hard-coding colours.

**Click a cell** → `GET /ab/cell?lat=..&lon=..&date=..` returns every value for that 1 km cell (popup):

```json
{"ewfi": 7.4, "fwi": 17.6, "fdr": 2, "burn_likelihood": 0.37, "area_hazard": 37.5, "area_risk": 19.0,
 "nearest_fire_km": 13.9, "flammability": 0.46, "density": 0.92, "water_prox": 0, "exposure": 0.30,
 "since_burn": 99, "since_harvest": 16, "fuel_mix": {"2": 0.26, "3": 0.62}}
```
`404` if the point is outside Alberta. `since_burn` / `since_harvest` of 99 means "none on record". `fuel_mix` keys are FBP fuel codes (2 = boreal spruce, 3 = mature pine, 31 = grass, 625/650/675 = mixedwood). `null` = no data.

**Province summary** (for a side panel) → `GET /ab/areas/summary?date=..&top=10`:

```json
{"bands": [{"band": "low", "min": 0, "max": 15, "share": 0.896}, {"band": "moderate", ...}, ...],
 "mean_risk": 7.9, "mean_hazard": 23.3,
 "top_blocks_10km": [{"lat": 52.87, "lon": -118.08, "mean_risk": 31.2, "communities": ["Jasper"]}, ...]}
```
`share` is the fraction of Alberta (0–1) in that band.

---

## 5. Communities and risk factors

`GET /ab/communities?date=2024-07-22` returns GeoJSON with 1,106 points. Optional filters: `min_level=advisory|alert|order` and `min_risk=40`.

```jsx
import { GeoJSON } from "react-leaflet";
<GeoJSON key={date} data={communities} pointToLayer={(f, latlng) =>
  L.circleMarker(latlng, { radius: 4 + f.properties.risk_score / 10, color: colourFor(f.properties.warning_level) })} />
```

One feature's `properties`:

```json
{
  "id": 48, "name": "Jasper", "kind": "town", "population": 4590, "population_estimated": false,
  "hospital_km": 0.15, "nearest_hospital": "Seton (Jasper) Healthcare Centre", "road_exits": 4,
  "risk_score": 50.7,
  "warning_level": "order", "warning_label": "Evacuation Order", "warning_reason": "Active fire at the community",
  "nearest_fire_km": 0.0, "nearest_fire": "451 (started 2024-07-22)",
  "factors": {"fire_proximity": 1.0, "fire_weather": 0.217, "burn_likelihood": 0.702, "fuel": 0.235,
              "exposure": 0.599, "evacuation_difficulty": 0.25, "medical_access": 0.001},
  "top_factors": ["fire_proximity", "burn_likelihood", "exposure"],
  "raw": {"nearest_fire_km": 0.0, "area_hazard_5km_mean": 42.0, "ewfi_10km_mean": 6.51, "ewfi_near_max": 10.47,
          "fire_danger_class": 4, "fuel_10km_mean": 0.235, "burn_likelihood_5km_max": 0.702,
          "population": 4590, "road_exits": 4, "hospital_km": 0.1}
}
```

- `factors` (0–1) are good for a **bar chart / radar** (recharts is in the stack). `top_factors` tells you what to highlight ("Main drivers: fire nearby, burn likelihood, population").
- `raw` holds real-world numbers for the text ("Fire 0 km away · 4 roads out · hospital 0.1 km").
- `nearest_fire_km` / `nearest_fire` are `null` when no fire is burning in Alberta that day.
- `population_estimated: true` means the population is a default for that town size (70 % of places). Show "~" or "est.".
- `kind`: `city`, `town`, `village`, `hamlet`, `other`.

**Community detail + 30-day timeline** → `GET /ab/communities/{id}?date=2024-07-22`:

```json
{"id": 48, "name": "Jasper", "lat": 52.875, "lon": -118.082, "population": 4590, ...,
 "timeline": [{"date": "2024-07-19", "risk_score": 26.2, "warning_level": "none", "nearest_fire_km": 33.5}, ...],
 "day": { ...same fields as a feature's properties for that date... }}
```
`timeline` is a ready-made line chart of risk over the 30 days (Jasper jumps from ~25 to ~51 on 22 Jul).

---

## 6. Warnings panel

`GET /ab/warnings?date=2024-07-22&min_level=alert` (`min_level` defaults to `alert`; use `advisory` to include advisories):

```json
{"date": "2024-07-22",
 "counts": {"none": 1075, "advisory": 18, "alert": 11, "order": 2},
 "warnings": [
   {"community_id": 1000, "community": "Janvier South", "kind": "hamlet", "lat": 55.85, "lon": -110.91,
    "population": 61, "road_exits": 4, "risk_score": 57.6,
    "warning_level": "order", "warning_label": "Evacuation Order", "warning_reason": "Active fire 2 km away",
    "nearest_fire_km": 2.0, "nearest_fire": "1407 (started 2024-07-16)",
    "factors": {...}, "top_factors": [...], "raw": {...}}, ...]}
```

Already sorted most urgent first (Order → Alert → Advisory, then by risk). This fits the existing "Urgent Warnings" `<aside>`: show `counts` as badges, then a card per warning. Clicking a card can fly the map to `lat/lon` and load its route (next section).

---

## 7. Escape routes

`GET /ab/routes/{community_id}?date=2024-07-22` (`&alternatives=0..3`, default 1):

```json
{"community_id": 27, "community": "Hinton", "status": "ok",
 "closed_road_segments": 3548, "safe_destinations": 88, "community_is_safe_destination": true,
 "routes": {"type": "FeatureCollection", "features": [
   {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-117.588, 53.399], ...]},
    "properties": {"route": "primary", "from": "Hinton", "to": "Edson", "to_id": 28, "to_hospital_km": 2.4,
                   "minutes": 57.1, "km": 85.1,
                   "roads": ["Switzer Drive", "trunk", "16 / Yellowhead Highway", "16 / 4 Avenue", "51 Street"],
                   "max_hazard": 44.1, "closed_km": 0.0, "closest_fire_km": 22.2, "at_risk": false}}]}}
```

- Draw with `<GeoJSON data={res.routes} style={f => ({ color: f.properties.route === "primary" ? "#2166ac" : "#92c5de", weight: 5, dashArray: f.properties.at_risk ? "8 6" : null })} />`.
- `route`: `primary` (fastest) or `alternative` (to a different town).
- `at_risk: true` means the route crosses high hazard, passes within 10 km of a fire, or uses a closed road. Show a warning icon.
- `roads` lists road names in order (`ref / name`; a bare class like `trunk` means the road has no name).
- **`status` values. Handle all four:**

| `status` | Meaning | UI |
|---|---|---|
| `ok` | Normal routes | draw them |
| `only_through_closed_roads` | Every way out is closed. Routes shown are the least-bad, with `closed_km` > 0 | draw them red/dashed + show `message` (needs escort / air evacuation) |
| `no_safe_route` | No road reaches a safe town | no lines, show `message` (rescue priority) |
| `no_road_access` | No major road within 5 km (fly-in community) | no lines, show `message` |

Jasper on 22 Jul returns `only_through_closed_roads`: Hwy 16 east runs through the fire. That matches 2024, when evacuees went west into BC. BC roads are deliberately not included.

---

## 8. Fires and hospitals layers

- `GET /ab/fires?date=2024-07-22` → GeoJSON polygons of fires burning that day. `properties`: `nfireid`, `start`, `end`, `cause`, `final_ha`. These are **final 2024 perimeters**, not the size on that day, so say so in the legend.
- `GET /ab/hospitals` → the same StatCan ODHF list `HospitalMarkers.jsx` already loads (144 Alberta hospitals). You can keep reading the CSV or switch to this.

---

## 9. What-if scenarios

`POST /ab/scenario` takes a real day, makes it hotter/drier/windier and/or adds made-up fires, then rescores everything:

```js
const res = await axios.post(`${API}/ab/scenario`, {
  date: "2024-07-22",
  weather_scale: 1.3,                                       // 1 = real day, 1.3 = 30 % worse fire weather
  new_fires: [{ lat: 56.73, lon: -111.45, radius_km: 3 }],  // optional, e.g. from a map click
});
```

Response:

```json
{"scenario_id": "1",
 "warning_counts": {"none": 1068, "advisory": 22, "alert": 13, "order": 3},
 "baseline_warning_counts": {"none": 1075, "advisory": 18, "alert": 11, "order": 2},
 "mean_area_risk": 8.3,
 "tile_urls": {"risk": "/ab/tiles/risk/scenario-1/{z}/{x}/{y}.png", "hazard": "...", "ewfi": "...", "burn_prob": "..."},
 "communities": [{"community_id": 7, "community": "Fort McMurray", "risk_score": 44.8, "baseline_risk_score": 20.2,
                  "warning_level": "order", "baseline_warning_level": "none", "warning_reason": "...",
                  "top_factors": [...], "factors": {...}, "raw": {...}, "lat": ..., "lon": ..., "population": ...}]}
```

- `communities` lists only towns with a warning or whose score rose by 5 or more. It's a "before → after" list.
- Show the scenario map with `` `${API}${res.tile_urls.risk}` `` as the tile URL.
- Routes under the scenario: `GET /ab/routes/{id}?scenario_id=1`.
- Scenarios live in server memory (last 20). After a backend restart, re-POST.

---

## 10. Other endpoints

- `GET /ab/meta`: dates, legends, the tile URL template, and the current thresholds and weights. Load it once at startup.
- `GET /ab/model`: burn-likelihood model details, for an "about the model" panel. Its accuracy is modest (AUC ≈ 0.63), so don't oversell it.

---

## 11. Suggested screens

1. **Map + date slider**: `risk` tile layer (with a toggle for the other layers), community circles coloured by warning, fire polygons, hospitals.
2. **Warnings panel** (existing aside): counts plus sorted cards. Clicking one flies to the town and draws its route.
3. **Community drawer**: score, factor bar chart, top drivers, the 30-day timeline chart, and the route summary (destination, minutes, roads, at-risk flag).
4. **What-if panel**: weather slider (1.0–2.0), "add fire" by clicking the map, run, then show before → after counts and changed towns.

## 12. Caveats to show in the UI

- Data is a **2024 replay**, not live.
- Fire outlines are end-of-season perimeters.
- Many small-town populations are estimates (`population_estimated`).
- Risk weights and thresholds are team assumptions, all editable in `backend/config.yaml`. Rebuild after changing them.
