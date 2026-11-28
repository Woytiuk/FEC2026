# FEC critical infrastructure layers (AB, BC, YT, NT)

Built 2026-11-28 from **Overture Maps release 2026-11-18** (open data, mostly OpenStreetMap-derived; places theme from Meta/Microsoft/Foursquare etc.).
Clipped to the four provincial/territorial boundaries (Overture divisions). Every feature has `province` and `source` fields.

Files on the laptop (C:\Users\jackf\Fire maps\infrastructure), split to fit the 25 MB transfer limit
- `fec_infrastructure_noroads.gpkg` / `_EPSG3978.gpkg`: every layer except roads.
- `fec_roads_highways*.gpkg.zip` (motorway to secondary) and `fec_roads_tertiary*.gpkg.zip`.
- `fec_infrastructure_geojson.zip`: one GeoJSON per layer (EPSG:4326), incl. roads_major.

Full files in the project folder (fire-data/infrastructure/)
- `fec_infrastructure.gpkg` (EPSG:4326) and `fec_infrastructure_EPSG3978.gpkg` (same CRS as the CWFIS rasters): all layers below except roads_all.
- `fec_infrastructure_geojson.zip`: one GeoJSON per layer (EPSG:4326).
- `fec_roads_all.gpkg.zip`: every road incl. residential/service/track (1.1 M segments, 450 MB unzipped).

| Layer | Count (AB / BC / NT / YT) | What's in it |
|---|---|---|
| roads_major | 181,690 (105k / 74k / 1.2k / 1.4k) | OSM motorway, trunk, primary, secondary, tertiary; fields road_class, ref, surface |
| roads_all | 1,113,152 | all OSM road classes |
| hospitals | 496 (237 / 235 / 14 / 10) | OSM hospital grounds (centroids) + Overture places named hospital / health centre / nursing station. `tier` = hospital vs "health centre / clinic (check)" |
| food_distribution | 6,717 (3227 / 3391 / 62 / 37) | grocery, convenience, warehouse clubs, wholesalers, food distributors, food banks (places) + OSM industrial warehouse/depot/distributor sites (not all food) |
| communities | 2,303 (1146 / 1027 / 54 / 76) | populated places: city/town/village/hamlet; `population` where known |
| water_treatment | 573 (218 / 326 / 20 / 9) | OSM water_works / wastewater_plant, wastewater lagoons (446), name matches, water utility places |
| water_storage_points | 580 | water towers, covered reservoirs, storage tanks (water content or untyped tanks tagged water) |
| water_storage_reservoirs | 4,404 polygons | OSM reservoirs (3216) and basins (1181; some are stormwater ponds); `area_km2` |
| water_source_access | 28,936 | fire hydrants (26,989), drinking water points (1,825), springs (122) |
| gas_stations | 4,044 (2185 / 1794 / 26 / 39) | gas, fuel and truck stations (places, confidence >= 0.5) |
| power_generation | 2,643 | OSM power plants (366) + non-solar generators (wind turbines, hydro, gas, diesel); `energy_source`, `output`, `operator`. Rooftop/small solar generators dropped |
| region_boundaries | 4 | AB, BC, YT, NT |

Gaps and guesses (be honest about these on the map)
- **Water treatment is the weakest layer.** OSM barely maps drinking-water plants here (only 4 tagged water_works). Lagoons dominate. Official lists (BC drinking water systems, Alberta EPEA-approved systems) were not reachable from my machine.
- **Hospitals** are a mix; some OSM campuses have 2+ polygons and a few clinics slip through as "check". The authoritative list is StatCan's Open Database of Healthcare Facilities (ODHF), which was blocked here; it can be pulled on the laptop and swapped in.
- **Water source access**: hydrants are well mapped in cities, nearly absent elsewhere. No water wells or fire-fighting intakes in the data. Lakes/rivers themselves are not included (use CanVec/NHN hydro if needed).
- **Power**: AB has many individual wind turbines; filter `facility_type = 'power plant'` for stations only. Official CER/NRCan power plant inventory was blocked.
- **Food distribution**: large distribution centres are under-represented; convenience stores are included because in the north they are often the grocery. Filter on facility_type if you want only grocery/wholesale.
- Places data (hospitals, food, gas) can contain closed or misplaced businesses; confidence >= 0.5-0.6 was used.
- NT/YT counts are small because the territories are sparsely populated and sparsely mapped.

Blocked from the cloud machine: Geofabrik, Overpass, StatCan, open.canada.ca, NRCan FTP. Overture on AWS was the only open bulk source reachable.
Licences: OSM-derived data ODbL (credit "© OpenStreetMap contributors"); Overture places CDLA-Permissive-2.0.
