---
title: RouteShield NER
emoji: 🛣️
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# RouteShield NER

For the complete local website and PostGIS workflows, start with [START HERE - Full Project.md](START%20HERE%20-%20Full%20Project.md). The full site's home is `http://127.0.0.1:8080/`. The standalone route planner, local closure desk, and research site remain available on port 8786 without Docker. See [Local reliability update](LOCAL%20RELIABILITY%20UPDATE.md) for weather caching, road restriction evidence, and local review. Neither mode publishes the website.

## Main local release

### Showing the live map

Open **http://127.0.0.1:8786/map**. Search for an origin and a destination, then select each matching location. The road map, directions, journey estimate and hazard evidence update on the same page. The earlier faculty link opens this same searchable map.

In live mode select two endpoints, select **Start journey**, and allow location access. The browser needs localhost or HTTPS and an accurate device fix. A desktop far from the selected route will show off-route status. Only the foreground browser session tracks movement. The standalone release displays when field reports, forecast samples or mapped restriction checks are unavailable.

Extract the entire ZIP. With Python 3.10+ available, double-click **Start RouteShield.cmd** and visit **http://127.0.0.1:8786/map**. On macOS/Linux run `python3 -m ner.planner_server --port 8786` from `backend`. The built website and India place index are included.

Search by place, choose map pins, or enter latitude and longitude. The main map builds freight routes across the eight Northeast states and the northern West Bengal connector. The prepared road database and a local highway overview ship with the app. The standalone launcher requires no API keys. Try Guwahati to Shillong, then open **Compare a possible hold** or **Test a road closure**. The detailed walkthrough explains how to interpret an unknown clearance and demonstrate a detour. [Regional routing, data sources and faculty walkthrough](docs/REGIONAL_ROUTING.md)

**Trip settings** controls the crew, rests, stop and deadline. Enter durations as hours:minutes or with units such as `2h 15m`. Use **Record an actual trip** at departure with the driver's agreement. Finish and export the observation from **Trip records** on the same browser. The regional comparison baseline is the local road-class driving estimate. Out-of-region routes use the OSRM car estimate as baseline.

The bundled search index contains 660,063 India place records. Detailed basemap tiles, supplementary address search and out-of-region directions use public services. Set `ROUTESHIELD_GEOCODER`, `ROUTESHIELD_ROUTER` or `ROUTESHIELD_OVERPASS_URL` for compatible alternative services. Refresh the place index with `python -m tools.build_place_index IN.zip admin1CodesASCII.txt ner/india_places.sqlite` from the backend. [GeoNames data](https://www.geonames.org/) | [OpenFreeMap](https://openfreemap.org/quick_start/) | [Photon](https://github.com/komoot/photon) | [FOSSGIS directions](https://routing.openstreetmap.de/about.html)

Open **Use trained rainfall model** for held-out replay or **Predict from recent rainfall** to supply seven preceding daily totals for a post-training trip date. Exposure, operational holds and crew settings are separate inputs. Twelve fixed trips remain for the reproducible paper experiment. See [scope audit](docs/SCOPE_AUDIT.md) and [data and reproducibility](docs/LOCAL_RESEARCH.md).

## Start the map dashboard

The development launcher serves the React dashboard and Python comparison API together at **http://127.0.0.1:8766/**. The development ZIP includes the built frontend. From a source-only checkout, run `npm ci` and `npm run build` inside `frontend` first. Use **Custom scenario** for the original long-haul example. With the full GIS stack, **Operations map** opens the regional console at `/operations`.

The Shillong pilot includes twelve directional trips with distinct candidate paths on the cached 6 November 2026 OSM network. Road geometry is © OpenStreetMap contributors under ODbL (https://www.openstreetmap.org/copyright). Distances use a local projection. Moving times use assumed road-class speeds. The first path minimizes modeled moving time and the alternative penalizes segments shared with the first. The graph covers selected road classes and basic access and direction tags. Detailed truck restrictions and measured event delays require field validation.

## Start the custom planner

This is the working copy for changes after Monday's presentation. On Windows, double-click **Start Planner.cmd** with Python 3.10+ installed. Open **http://127.0.0.1:8766/planner/**. On other systems, run the following from the project directory (use `python3` if needed).

```sh
cd backend
python -m ner.planner_server --port 8766
```

The local planner uses only Python’s standard library and bundled browser assets. Compare the two illustrative routes, change the inspection probability, inspect the driver timelines, and download the scenario inputs and results as JSON. A delivery deadline is expressed in minutes after departure. With the default one-driver policy and 18-hour deadline, the rain corridor wins at a 20% chance of a 72-hour inspection on the other corridor. Change the chance to 1% and compare again.

With the full GIS stack below, open **Plan this delivery** in the route comparison panel. The planner imports the two candidates’ estimated moving times in whole minutes. Identical paths yield one candidate. The import is a point-in-time snapshot. Operational event assumptions start at zero for imported candidates. The database-backed map and the field-reporting workflow require the full stack.

The backend evaluates the two inspection outcomes exactly. Each route has a single midpoint event location, a configurable driver limit and qualifying rest duration, and optional toll, weather and declared personal stops. The second driver can rest while riding. These are illustrative policies. Real event locations, measured wait distributions, daily duty rules and calibrated hazard inputs are future work. The API uses `POST /api/v1/journeys/compare` in both launch modes.

For a repeatable sensitivity experiment, download the example scenario from the planner. From `backend`, run `python -m tools.inspection_sweep "path/to/routeshield-scenario.json" "Inspection corridor"`. It prints a CSV for inspection probabilities from 0% to 100% in one-percentage-point increments, for one and two drivers. Each row identifies a recommended route and its expected duration and lateness under the supplied assumptions. Tied routes get one row each. Use shell redirection to save the CSV.

Run the dependency-free planner checks from `backend` with `python -m unittest discover -s tests -p test_journeys.py`. The remaining sections document the imported GIS stack and its separate setup.

```text
ner-logistics/
├── compose.yaml
├── README.md
├── docs/
│   ├── CAPSTONE.md
│   └── VERIFICATION.md
├── backend/
│   ├── Dockerfile
│   ├── postgres.Dockerfile
│   ├── requirements.txt
│   ├── schema.sql
│   ├── ner/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── contracts.py
│   │   ├── ingest_ner_geodata.py
│   │   ├── main.py
│   │   ├── ml_hazard_model.py
│   │   ├── models.py
│   │   ├── routing_engine.py
│   │   └── telematics_ws.py
│   └── tools/
│       └── benchmark_routes.py
└── frontend/
    ├── Caddyfile
    ├── Dockerfile
    ├── index.html
    ├── package.json
    ├── package-lock.json
    ├── postcss.config.cjs
    ├── tailwind.config.ts
    ├── tsconfig.json
    ├── vite.config.ts
    ├── public/
    │   ├── icon.svg
    │   ├── icon-192.png
    │   └── icon-512.png
    └── src/
        ├── api.ts
        ├── Dashboard.tsx
        ├── db.ts
        ├── FieldReporterPWA.tsx
        ├── main.tsx
        ├── MapCanvas.tsx
        ├── styles.css
        ├── sw.ts
        ├── ui.tsx
        └── useTelematics.ts
```

Training records, chronological splits and held-out results are available from the Research page. See [observed training data](docs/OBSERVED_DATA.md) for sources, scope and reproducibility. The simulator is optional and disabled by default. Actual fleet delay accuracy requires observed trips.

## Start locally

Install Docker Desktop or Docker Engine with Compose. Copy `.env.example` to `.env`. Define distinct passwords for the bootstrap, web, ingest and weather database accounts, a review token, and the gateway username and password hash. Generate each database password and the review token separately with `python -c "import secrets; print(secrets.token_hex(24))"`. Generate the Caddy hash interactively with `docker run --rm -it caddy:2.10.2-alpine caddy hash-password`, then put the hash in single quotes in `.env`. Obtain an [OpenTopography API key](https://portal.opentopography.org/apidocs/) for NASA SRTMGL1 access.

Run from the project root. Use the release guide for an existing database volume.

```sh
docker compose --profile pipeline --profile weather build
docker compose up -d db
docker compose run --rm ingest python -m ner.ml_hazard_model train
docker compose run --rm ingest
docker compose --profile weather run --rm weather python -m ner.ml_hazard_model refresh
docker compose --profile weather up -d
```

Open [Operations](http://localhost:8080/), [Field reporting](http://localhost:8080/field-report), or [OpenAPI docs](http://localhost:8080/docs) and authenticate using the gateway login. OSM and DEM retrieval can take time, and both are cached between runs. The weather service refreshes on startup and every 30 minutes. To recover from a failed weather request after successful geography import, run `docker compose --profile weather run --rm weather python -m ner.ml_hazard_model refresh`. If the API was started before training, restart it to load the model. The normal startup expects a single FastAPI process so only one simulator writes fleet telemetry.

For a direct VS Code development run, provision PostgreSQL 16 with PostGIS and pgRouting, apply `backend/schema.sql` and provision the roles with `backend/database/roles.sql`. Set `DATABASE_URL` to the appropriate role for each terminal. Set `OPENTOPOGRAPHY_API_KEY` for import and `NER_REVIEW_TOKEN` for the API. Use the Caddy setup for an authenticated preview and keep direct development endpoints private and loopback-bound. From `backend`, install `requirements.txt` in a virtualenv, run the same two Python module commands, and start `uvicorn ner.main:app --host 127.0.0.1 --port 8000`. In another terminal under `frontend`, run `npm ci`, `npm run build`, and `npm run preview`. Use the preview URL for service-worker testing. Vite's development server runs the frontend without a production service worker.

## End-to-end demo

1. On the dashboard, select Guwahati to Imphal and compare the two ETAs. Toggle a monsoon scenario and move the rainfall slider. Changing a scenario affects the current console's comparison and risk layer. The fleet simulation continues to respond to live risk and incident data.
2. Open Field reporting, download the corridor map once, and let the service worker install while connected. Switch DevTools or the device to offline mode. Reload `/field-report`, drop a pin on an imported road, select passability, attach a photo, and save. Check **Pending Sync**.
3. Restore connectivity. The foreground listener flushes the queue. A supported browser can also send pending work through Background Sync. A submitted report updates the graph revision. A matched report only changes routing after review and while its routing validity is current. Open dashboards query the new revision from the fleet stream or periodic status polling. A report stays unmatched when zero or multiple distinct physical roads are within 120 m. An offline report ID is immutable and safe to replay.
4. Resolve test closures after the demo using the review endpoint. It accepts `verify` to give a matched road report a six-hour routing window and `resolve` to end its effect. Other valid reports or administrative closures can still affect that segment.
5. Run `python backend/tools/benchmark_routes.py --username YOUR_GATEWAY_USER` for per-corridor warm p50/p95 and first-request wall times. Use `--rain 180` to include scenario inference. Capture results on the deployment hardware before quoting a sub-second SLA.

## The data and the graph

- OSMnx requests a directed driving network inside the India ADM2 footprint intersected with the import bounding box. It keeps tagged national and alternate roads down to tertiary. `highway_ref` holds observed tags and the ingest prints NH-6, NH-27 and NH-29 matches. Source tags, coverage, changed alignments, actual connectivity and legal turn restrictions should be audited locally. The importer preserves unsimplified directed OSM segments and parallel edges. It snaps requested points to imported nodes.
- OpenTopography serves NASA SRTMGL1 at one arc-second. Ingestion samples every approximately 30 m along each line, uses geodesic pixel dimensions for the slope raster, and records the 90th percentile terrain slope plus median elevation per edge. Fewer than 80% valid samples leave the slope unscored. Terrain steepness differs from engineered roadway grade. This resolution cannot resolve retaining walls, individual cut slopes, drainage or slope material.
- Open-Meteo precipitation for the previous 24 hours and preceding 48 hours determines a rainfall band. In the twelve fitted cells, the optional GIS engine uses its relative exposure rank from NASA catalog report days. Missing or stale values are unscored. Segment slope remains available as terrain metadata.
- Fastest and risk-weighted routes both obey current closures. A matched and verified single-lane report halves the assumed traversal speed during its validity window. A weather update writes only against the same geography generation it read and carries its request timestamp and model digest. Snapshot caches use a revision counter. Geodesic distance divided by the global speed cap is a lower bound on travel time, so A* remains admissible under nonnegative risk penalties.
- The district denominator is the physical length of imported roads assigned by midpoint. The numerator counts mapped roads included in an open, strongly connected component with at least one hub, counting directions once per physical roadway. It measures graph connectivity inside the imported study area. It does not measure the share of people with access or guarantee connection to any particular depot.
- If explicitly enabled with NER_FLEET_ENABLED=true in the API environment, the 25 vehicles are simulated on imported road geometry. They react to graph revisions at road nodes; if the road under a vehicle closes, it waits at its current location. Geofence entries use a 5 km buffer in a regional metric projection. Alerts are emitted on entry or if a nearby road escalates to a closure and the latest 60 are streamed in each frame. Fleet locations are persisted; a simulator restart starts a fresh run.

## HTTP and WebSocket contract

| Path | Purpose |
|---|---|
| `GET /api/v1/status` | Graph revision, geography generation, separate closed/elevated/scored edge counts and weather freshness |
| `POST /api/v1/route` | `origin`, `destination`, `risk_aversion` and optional `simulation_rain_mm` |
| `GET /api/v1/roads` | Revision-tagged viewport envelope with risk GeoJSON and a truncation flag |
| `GET /api/v1/district-connectivity` | District ID, name and accessibility score independent of route selection |
| `GET /api/v1/incidents` | Recent unresolved incidents as GeoJSON |
| `POST /api/v1/incidents` | Multipart `report` JSON and optional `photo` JPEG |
| `PATCH /api/v1/incidents/{id}` | Verify or resolve with `X-Review-Token` |
| `GET /api/v1/offline-tiles` | Versioned tile URL manifest |
| `GET /api/v1/tiles/{z}/{x}/{y}.pbf` | PostGIS-generated OSM road tiles, source zooms 6–10, overzoom on device |
| `WS /ws/telematics` | Simulated fleet snapshots and geofence alerts |

The provided Caddy configuration authenticates HTTP, WebSockets and service-worker uploads on a localhost-only port. For field use, run behind the organization's HTTPS gateway with individual staff identities. Keep the database and direct API ports private. Configure data retention for field photos and GPS records before field enrollment. Offline reporting uses locally stored fonts, app shell and optional predownloaded region-specific road tiles. CARTO imagery/style resources and visual terrain remain online dependencies. An install must complete at least once online, and browser storage policy can evict downloaded packs.

See the [Batch 1/2 migration guide](docs/BATCH_1_2_RELEASE.md) for existing databases and the [Batch 3–5 release guide](docs/BATCHES_3_5_RELEASE.md) for application behavior and verification.

## Data and API references

- [OpenStreetMap attribution and ODbL](https://www.openstreetmap.org/copyright)
- [OSMnx documentation](https://osmnx.readthedocs.io/en/stable/user-reference.html)
- [OpenTopography API and DEM access notes](https://portal.opentopography.org/apidocs/)
- [Open-Meteo forecast API and usage terms](https://open-meteo.com/en/docs)
- [geoBoundaries ADM2 API](https://www.geoboundaries.org/api.html)
- [CARTO basemap documentation](https://docs.carto.com/carto-user-manual/maps/basemaps)
- [MapLibre terrain specification](https://maplibre.org/maplibre-style-spec/terrain/)
- [Browser Background Synchronization API](https://developer.mozilla.org/en-US/docs/Web/API/Background_Synchronization_API)
