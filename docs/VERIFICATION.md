# Verification

## RouteShield planner revision

The production frontend built with TypeScript, Vite and the PWA worker. The Python 3.12 suite ran 15 tests successfully and skipped three PostGIS integration cases that require a test database. Planner-specific checks cover inspection probability, score units, deadline equality, closures, ties, rest overlap, crew handover, validation and both HTTP entry points. A Chrome smoke check exercised the default scenario, an edited probability, closing both routes, reset, a 360 px viewport and a single imported map route.

The full regional data import, measured fleet outcomes and a deployed Docker/PostGIS stack remain unverified in this revision. The following table records the incoming project's reported checks.

| Check | Result |
|---|---|
| Python 3.12 | Compiled the modules and generated the FastAPI OpenAPI schema. Source and dependencies are specified for Python 3.11 or later. |
| React and PWA build | TypeScript and Vite passed. Workbox generated a service worker with 23 app-shell, manifest, icon, font, and code entries. |
| PostgreSQL and PostGIS API integration | Passed paired A* routing, scenario scoring, vector-tile generation, same-ID replay, changed-payload conflict, closure rerouting, resolution, and a WebSocket frame containing 25 trucks and closure alerts. Tested on an isolated PostGIS fixture. The pgRouting extension setup is part of the target PostgreSQL 16 image. |
| Outbox behavior | Passed offline save, Blob persistence, reconnect logic, transient retries, successful delivery cleanup and permanent error handling using an IndexedDB-compatible test store. |
| Chromium operations console | Loaded the MapLibre canvas, selected a corridor, displayed both alternatives and the live WebSocket state, and submitted a 180 mm scenario from the rainfall slider. |
| Chromium field workflow | Downloaded 207 MVT tiles, reloaded the production PWA offline, saved a report with a compressed photo, reloaded again, reconnected, and received a matched PostGIS receipt. |
| Live upstream data | Fetched two NER weather cells from Open-Meteo and retrieved geoBoundaries ADM2 data intersecting the study area (71 districts). The Overpass smoke request timed out in this environment. Completing the real study-area import requires reachable Overpass and authorized SRTMGL1 access. |
| Full PostgreSQL 16 deployment and route performance | Run Docker Compose and the included benchmark against your full, imported graph to verify pgRouting installation, production deployment settings, and end-to-end p95. Fixture timings do not establish a full-corridor SLA. |

Use the README demo to check the field-reporting page on the intended mobile browser and your authenticated HTTPS gateway, including automatic background delivery when the page is closed.
# Regional main-map verification · 30 November 2026

The final local pass ran 52 backend tests and 12 subtests successfully, including the database cases on an isolated PGlite/PostGIS fixture. The TypeScript check and production frontend build passed. Real place search, regional routes, the hold crossover, exclusion and restoration of a mapped road, device-local trip persistence and paired errors were exercised in headless Chrome. The mobile check used a 360 px viewport. GPS progression, a wrong turn, recalculation from the last valid fix and arrival used injected positions in a separate test profile. The test records do not contribute to research results.

Direct graph checks returned routes for Guwahati–Shillong, Gangtok–Guwahati, Itanagar–Tezpur, Kohima–Imphal and Aizawl–Agartala. The controlled NH6 exclusion changed the Guwahati–Shillong primary result from 94.76 km and 149 modeled driving minutes to 161.65 km and 302 modeled driving minutes. Live tests received five forecast samples per candidate and a USGS response. The public Overpass endpoint returned a capacity error during one test. The app exposed the missing current access coverage and retained the local road checks. [Faculty walkthrough and data limitations](REGIONAL_ROUTING.md)

The following entries describe earlier milestone checks.

