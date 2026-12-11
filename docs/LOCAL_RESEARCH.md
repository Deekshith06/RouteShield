# Shillong pilot · data and reproducibility

The route desk searches the bounded Shillong road graph at request time. Four fixed endpoints supply the twelve reproducible research trips. The web app accepts mapped streets, indexed hospitals and coordinate pins. The dedicated project website and research results are served at `/project`, the dispatch workspace at `/dispatch`, and the custom long-haul planner at `/planner/`.

## Packaged inputs

| Input | Origin and scope | Use |
|---|---|---|
| `datasets/shillong_roads.json.gz` | © OpenStreetMap contributors, ODbL. Overpass snapshot dated 6 Nov 2026. | Road geometry and basic access tags. Road-class speeds are assumptions. [Attribution](https://www.openstreetmap.org/copyright) |
| `datasets/nasa_shillong_tile.zst` and tile metadata | Public LHASA raster dated 4 Nov 2026. Metadata includes the original GeoTIFF URL, byte range, transform and no-data code. | Sample each road segment at its midpoint. Sum score × km. Report coverage and both exposure bounds. [NASA LHASA](https://github.com/nasa/LHASA) |
| `backend/ner/shillong_era5.json` | ERA5 reanalysis via Open-Meteo, requested at 25.58°N, 91.89°E. Returned grid 25.5°N, 92°E. Local daily precipitation in mm, 2015–2025. Open-Meteo attribution, CC BY 4.0. | Rainfall labels and lagged features. The trained model card includes the download URL and raw SHA-256. [Historical weather](https://open-meteo.com/en/docs/historical-weather-api) |
| Operational holds | User-entered minutes, likelihoods, crew policy and closures. | Simulated delivery outcomes. No private fleet data is included. |

## Rebuild locally

Run the first two commands from the project root. The tile decoder requires Node with `zstdDecompressSync` (tested with Node 24). The Python steps use only the standard library.

```sh
node backend/tools/clip_lhasa.cjs datasets/hazard_tile_metadata.json datasets/nasa_shillong_tile.zst backend/ner/lhasa_clip.json
python backend/tools/build_dispatch_pilot.py datasets/shillong_roads.json.gz backend/ner/dispatch_pilot.json
cd backend
python -m tools.train_rain
python -m tools.evaluate_routes
python -m unittest discover -s tests -p test_research.py
python -m unittest discover -s tests -p test_journeys.py
python -m ner.planner_server --port 8781
```

Restart the server after rebuilding artifacts. To rebuild the React bundle, run `npm ci` then `npm run build` in `frontend`. The optional database-backed regional console has separate requirements in the README.

The packaged interactive engine loads the same compressed road extract from `backend/ner/shillong_roads.json.gz`, which is included in the optional backend container. If replacing the research extract, copy the updated archive there as well. Training produces both the frozen chronological-evaluation artifact and `rain_full.json`, fitted on all eligible samples. The final model accepts a post-training date and seven preceding daily rainfall totals. The archive example uses the last seven available days to predict 1 January 2026. Only the chronological model has reported held-out performance.

## Interpretation

### Historical disruption warnings and navigation

Run `python -m tools.train_hazards` from `backend` to reproduce the regional model. The inputs are the [GDIS authors’ replication archive](https://www.prio.org/publications/12638), the [USGS earthquake catalog](https://earthquake.usgs.gov/fdsnws/event/1/) and ERA5 daily precipitation via Open-Meteo (the exact multi-location URL is in `datasets/corridor_daily_rain.json`). GDIS reports affected administrative areas by centroid. A plotted location can represent a large area. The earthquake CSV selects magnitude ≥4.5, 2000–2025, 6–38°N and 67–98°E. GDIS spans 1960–2018. The same bounding box defines 992 one-degree training cells. Reporting changes, population, incomplete records and centroid placement affect estimates.

For each hazard and cell, the training target is whether the catalog contains at least one record in a year. Multiple records in the same cell-year count once. Five pseudo-years at the regional mean shrink sparse rates. Final fits use the full period. Evaluation first fits only earlier years, then compares Brier scores with a pooled-frequency baseline on GDIS 2009–2018 or USGS 2020–2025. Scores including weak classes are stored in `backend/ner/hazard_history.json`. The route shows report-years from the highest fitted cell for each hazard and the approximate kilometre where the route enters that sampled cell. The month-specific rainfall statistic uses the nearest archive site within 35 km and displays the highest matched frequency; twelve requested sites cover selected corridors only. Hazard reports cannot establish that a truck was delayed.

Outside the downloaded region, mapped road checks query OpenStreetMap via Overpass around five route checkpoints (1.5 km search radius). A restricted way must share a consecutive pair of road vertices. The full GIS server also checks unexpired, reviewed, road-matched field reports within 35 m. Reports on a nearby road require a shared consecutive segment to match. On regional routes, the app also checks current access tags by road ID. [Regional coverage and rerouting](REGIONAL_ROUTING.md) Candidates with matched restrictions or nearby verified blockages are held for review. Coverage and service outages are shown. The standalone launcher has no field-report database.

Start journey uses foreground browser geolocation on localhost or HTTPS. Precise fixes update the marker and clip the selected polyline. Off-route and inaccurate fixes pause progress. Ending, arriving, changing route or leaving the page releases the location watch. Vehicle fixes remain in browser memory. The map uses third-party basemap tiles for the area in view.

Outside the downloaded region the main map reports the OSRM car estimate separately from a freight planning scenario. For each maneuver, the latter takes the largest of provider duration, distance at 60 km/h and time along the detailed road geometry. Three successive vertices estimate the local bend radius. The scenario caps corner speed using 1 m/s² lateral acceleration and limits forward acceleration and braking to 0.6 and 1 m/s². These are explicit engineering assumptions. They require independent fleet-trip validation, particularly for mountain roads. Mapped truck access, load, gradients, actual congestion and seasonal pass closures remain uncertain.

Five equal-length portions of each candidate are represented by their midpoint. [Open-Meteo hourly forecasts](https://open-meteo.com/en/docs) are queried for those points around estimated freight passage times including scheduled crew rests and the planned midpoint stop. Each portion receives one fifth of the driving minutes for this approximation. A scenario allowance of 30% applies at snowfall ≥0.5 cm/h, precipitation ≥7.5 mm/h or gusts ≥65 km/h. A 15% allowance applies at lesser snowfall above zero, precipitation ≥2.5 mm/h or gusts ≥50 km/h. Otherwise the allowance is zero. Missing samples are displayed as unknown. Allowances count toward driver time before the simulator schedules rests. Changing valid crew or stop settings resamples the forecast hour. A hypothetical hold and weather-induced slowdown can shift actual passage. These factors are hypotheses for sensitivity testing. The rainfall classifier and its held-out evaluation remain specific to Shillong.

The main map checks distance to epicentres in the [USGS M4.5+ weekly feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php) within 50 km of the route. The NASA LHASA archive contributes a date, sampled coverage and peak value where the Shillong clip overlaps a route. These evidence layers flag exposure. Neither dataset establishes a pass opening time, road closure or delay duration. Forecast and earthquake requests are cached in 15-minute buckets.

The classifier estimates a daily ≥10 mm event in the ERA5 cell. Features use seasonal sine/cosine and prior-day, three-day and seven-day precipitation histories. Standardization and regularized logistic fitting use 2015–2022 samples only. The 2023–2025 test period is chronological. The reference predictor uses each calendar month's event frequency from training. Brier score averages squared probability error. These are retrospective estimates using reanalysis history that can arrive with a delay in practice.

In replay mode the regional wet-day event and the route's inspection event are assumed independent. Each outcome advances a shared vehicle clock. The selected route minimizes mean elapsed minutes + β × mean late minutes + λ × upper exposure in score-km. β is dimensionless and λ is minutes per score-km. A missing raster segment contributes its full length only to the upper bound. A reported closure excludes the candidate. The single fixed LHASA layer is a spatial sensitivity input even when replaying earlier weather dates.

The study evaluates all selectors against the same held-out day's ERA5 wet/dry class. Inspection-weighted delivery metrics are calculated from assumed durations. Twelve trips share each weather day. For example, a corridor-day count of 13,152 corresponds to 1,096 weather days. Treating all corridor-days as independent observations would overstate statistical precision. The published experiment is a conditional scenario comparison. Validation of real truck ETAs, inspection probabilities and deployment readiness remains separate work.
