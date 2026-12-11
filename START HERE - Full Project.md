# Run the full RouteShield NER project locally

This release is the full school project, not a hosted demo. It contains the home website, route planner, research desk, Shillong study, PostGIS operations console, field reporter and report review. The models and databases run on your computer. There are no subscription or API-key requirements for startup. The full server binds only to `127.0.0.1`, so it is not published or reachable from other computers.

## Windows setup

1. Extract the entire ZIP. Install Python 3.10+ if needed. For the database-backed parts, start Docker Desktop with its Compose support. The first build needs internet for the free runtime images and dependencies, and several GB of free disk. Allocate at least 4 GB of RAM to Docker for the local stack.
2. Double-click **Start Full Project.cmd**. Wait for `RouteShield is ready`. The first startup prepares the local PostGIS database using real roads from the bundled OpenStreetMap snapshot. It can take several minutes. Later starts keep the saved reports and skip the import if roads are already present.
3. Open **http://127.0.0.1:8080/**. Use **Stop Full Project.cmd** to stop the stack without deleting the database or reports.

On macOS/Linux with Python and Docker Compose, use `python3 start_local.py start` and `python3 start_local.py stop` from the project folder. If port 8080 is already taken, stop the service using it before starting this project. If startup fails, keep `.env.local` and the database volume; the failure can usually be diagnosed from Compose logs without resetting either.

### If Docker is not installed yet

Double-click **Start RouteShield.cmd** and open **http://127.0.0.1:8786/**. The same website opens in standalone mode: the main freight planner, local closure desk, local models, Shillong comparison and research work with Python alone. See [Local reliability update](LOCAL%20RELIABILITY%20UPDATE.md) for what the planner can and cannot verify. The home page marks the database features as requiring **Start Full Project**. Use **Start Faculty Demo.cmd** if you want the fully offline presentation route and don't need the live lookups.

## What to try

- **Route planner:** Search for Guwahati and Shillong or use the documented coordinates in `docs/REGIONAL_ROUTING.md`. Compare the alternatives, try a one-hour assumed hold, and try excluding a mapped road. Historical hazard evidence remains visible even when fresh data providers are unavailable. An unavailable access check never certifies that a road is open.
- **Research:** Inspect the holdout results and download the prepared training data. The bundled historical models reproduce the published results without internet. From `backend/`, run `python -m tools.paper_scores` and `python -m tools.paper_diagnostics`.
- **Network operations:** View the PostGIS road network. The default local import uses major roads in the study bounds; the separate Route Planner uses the wider regional road graph, including the Siliguri connector. District connectivity uses observed OSM roads assigned by midpoint to 2021 geoBoundaries district polygons. It describes only mapped roads in the study area, not every road in a district.
- **Field reports and review:** Submit a report with a location, type and passability. To review a real report, open **Report review** and obtain your token locally with `python start_local.py review-token`; do not share it or paste it in chat. The review page is for metadata and road matching; photos are not displayed there. The routing service applies an unexpired, verified blockage only after a road match. Test reports belong in a separate test database, not the real field report list.

For current weather, run `python start_local.py refresh-weather` after the full project starts. The app calls Open-Meteo from your computer; failed cells remain unknown. The rainfall scenario stays disabled without fresh observations inside the model’s fitted coverage. To explicitly enable simulated vehicles, launch with `python start_local.py start --simulate-fleet`. Those vehicles are synthetic, never live fleet GPS.

## Data sources

Road data: OpenStreetMap contributors, ODbL 1.0, with the original extract hashes in the SQLite metadata. District geography: geoBoundaries gbOpen IND ADM2, release gb80, Pathways Data Pvt. Ltd. and lgdirectory.gov.in, ODbL 1.0. The bundled district file selects source polygons touching the study area without changing their coordinates. See `backend/ner/observations/india_study_districts.source.json` for source URLs, vintage and checksums. Historical weather and report sources are documented in `docs/OBSERVED_DATA.md`.

## What this release does not claim

The road and weather datasets are real, but travel times and experimental holds are modeled. There is no measured fleet ETA validation. The landslide evaluation has very few positive reports and should not be presented as proof of reliable operational prediction. Online basemap, forecast and road-access providers can fail; the project can still route on its bundled map. Phone GPS, camera and use across devices depend on the browser and deployment environment; this private localhost release does not enable remote access. The original backup and Monday demonstration remain unchanged.
