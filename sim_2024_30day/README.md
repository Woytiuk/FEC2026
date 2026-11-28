# FEC 30-day simulation package: 19 Jul 2024 to 17 Aug 2024

Self-contained copy of everything needed to run and validate a 30-day burned-area simulation
over Alberta, BC, Yukon and NWT. Built by `build_sim.py` on 2026-11-28; nothing in
`Fire maps` was moved or changed. To use a different window run `python build_sim.py YYYY-MM-DD`
(delete the old subfolders first).

**Window:** 2024-07-19 to 2024-08-17 (30 days). Chosen because it covers the Jasper fire (started
22 Jul 2024) and has only 1 missing CWFIS index-day(s) out of 240.
**CRS:** everything is EPSG:3978 (NAD83 / Canada Atlas Lambert), metres.
**Total size:** 483 MB in 267 files (see `manifest.csv` for every file, its date and source).

## Folders

| Folder | What | Grid |
|---|---|---|
| `fire_weather/<index>/` | CWFIS daily FWI, FDR, ISI, BUI, DC, FFMC, DMC, DSR, one GeoTIFF per day, `<index>_YYYYMMDD.tif` | 557 x 915 cells, (4000.2944344703774, 4000.0) m, nodata -3.4028234663852886e+38 |
| `static/fuels/` | CFFDRS FBP fuel types (CWFIS 2026 edition) on the FWI grid (mode), 250 m and 100 m, plus `fuel_type_legend.csv` | FWI grid / 250 m / 100 m |
| `static/last_burn/` | NBAC most recent burn year (2011 onward) known on 2024-07-19; 0 = not burned since 2011 | 250 m and FWI grid |
| `static/harvest/` | CanLaD most recent harvest year (cutblocks), harvests after 2023 set to 0 | 250 m and FWI grid |
| `static/infrastructure/` | Roads, hospitals, food, water, gas, power, communities, region boundaries (see `README_infrastructure.md`) | vector, EPSG:4326 and EPSG:3978 |
| `ground_truth/` | NBAC 2024 perimeters of fires active in the window (gpkg + csv), and a burned mask raster | vector + 250 m and FWI grid |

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

Grids per index (from the first file of each index). The grids are NOT identical: FWI differ(s) slightly in pixel size / extent from the rest, so snap or resample to one grid before stacking.

| Index | Cols x rows | Pixel size (m) | Bounds (xmin, ymin, xmax, ymax) |
|---|---|---|---|
| FWI | 557 x 915 | 4000.294 x 4000.000 | -2378164, -50000, -150000, 3610000 |
| FDR | 557 x 915 | 4000.000 x 4000.000 | -2378164, -49618, -150164, 3610382 |
| ISI | 557 x 915 | 4000.000 x 4000.000 | -2378164, -49618, -150164, 3610382 |
| BUI | 557 x 915 | 4000.000 x 4000.000 | -2378164, -49618, -150164, 3610382 |
| DC | 557 x 915 | 4000.000 x 4000.000 | -2378164, -49618, -150164, 3610382 |
| FFMC | 557 x 915 | 4000.000 x 4000.000 | -2378164, -49618, -150164, 3610382 |
| DMC | 557 x 915 | 4000.000 x 4000.000 | -2378164, -49618, -150164, 3610382 |
| DSR | 557 x 915 | 4000.000 x 4000.000 | -2378164, -49618, -150164, 3610382 |

Static rasters:
- `static/fuels/FBP_fuels_*`: FBP fuel type codes, see `fuel_type_legend.csv` (e.g. 2 = C-2 boreal spruce,
  3 = C-3 mature pine, 13 = D-1/D-2 aspen, 31 = O-1a grass, 625/650/675 = M-1/M-2 mixedwood with 25/50/75 % conifer,
  101 = non-fuel, 102 = water, 105 = vegetated non-fuel). The FWI-grid version holds the most common fuel type in each 4 km cell.
- `static/last_burn/*`: calendar year of the most recent NBAC burn (2011 onward); 0 = not burned since 2011 or outside the 4 regions.
- `static/harvest/*`: calendar year of the most recent harvest (CanLaD, 1985 onward); 0 = no harvest recorded.
- `ground_truth/burned_*`: 1 = burned by a fire active in the window, 0 = not.

## Ground truth

- 692 perimeter pieces (260 started inside the window, the rest were already burning on 2024-07-19),
  3,518,512 ha in total: AB 762,774 ha, BC 903,214 ha, NT 1,671,438 ha, YT 181,086 ha.
- "Active" means the fire's start date (earliest of NBAC AG_SDATE / HS_SDATE) is on or before 2024-08-17
  and its end date (latest of AG_EDATE / HS_EDATE) is on or after 2024-07-19. Columns `FEC_SDATE`,
  `FEC_EDATE`, `STARTED_IN_WINDOW` and `ACTIVE_PAST_WINDOW` are added to each perimeter.
- NBAC gives the **final season perimeter**, not daily growth. Fires with `ACTIVE_PAST_WINDOW = yes`
  kept growing after 2024-08-17, so their perimeter overstates what burned inside the window. Fires
  already burning on 2024-07-19 include area burned before the window. Filter on these columns for a strict test.
- 22 2024 perimeter pieces have no start or end date in NBAC and were left out.
- `last_burn_year_asof_*` uses all 2011-2023 perimeters plus 2024 fires that had ended before
  2024-07-19. 2024 fires still burning on 2024-07-19 are left out of it (they are in the ground truth instead).
- On the 4 km FWI grid, rasters use `all_touched` so small fires still mark their cell; the 250 m rasters use the cell-centre rule.

## Missing days

| Index | Date | Status |
|---|---|---|
| bui | 2024-08-05 | derived from DMC + DC (see README) |

CWFIS published no grid for these index-days (see `..\missing_dates.csv`). A missing BUI day is
rebuilt from that day's DMC and DC with the standard Van Wagner (1987) BUI equations, since BUI is a
direct function of those two; the file carries a `NOTE` tag saying it is derived. All other files are
untouched copies.

## Sources

CWFIS daily fire weather grids (NRCan, OGL-Canada); CFFDRS FBP fuel types 2026 (NRCan);
NBAC 1972-2025 release 2026-05-13 (NRCan); CanLaD 1985-2025 v1.1 (NRCan); infrastructure from
Overture Maps release 2026-11-18.

## Known caveats for whoever builds the sim

- **Nodata differs between indices.** FFMC, DMC, DC, ISI, BUI and FWI use -3.4e38. FDR and DSR have
  *no* nodata value set in the file, so treat -3.4e38 (and anything below -1e30) as nodata there too.
- **Grids are not identical.** FWI is 4000.294 x 4000 m with bounds (-2378164, -50000, -150000, 3610000);
  the other seven are 4000 x 4000 m with bounds about (-2378164, -49618, -150164, 3610382). Same 557 x 915
  cells, offset by a few hundred metres. Snap everything to one grid before stacking. The FWI-grid
  static rasters (`*_FWIgrid_*`) are on the FWI grid.
- **The fuel map is the 2026 edition, i.e. after the 2024 fires.** Areas that burned in 2024 may
  already show post-fire fuel types. For a fair test, inside 2024 perimeters (see `ground_truth/`)
  consider using the pre-fire fuel type, or flag those cells. The 2026 grid marks only 2025 burns as
  non-fuel (code 105).
- **No fuel or harvest data north of about 70-74 N** (Banks and Victoria Islands, about 11 % of NWT).
- **Holdover fires.** A few 2024 BC fires (for example NFIREID 160 and 192) have an agency start date in
  2023 because they overwintered; their `FEC_SDATE` is in 2023.
- **22 undated 2024 perimeter pieces** were left out of the ground truth.
- **Ground truth is final-season perimeters**, not daily growth: filter on `STARTED_IN_WINDOW` and
  `ACTIVE_PAST_WINDOW` for a strict 30-day test.
