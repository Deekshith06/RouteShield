# Batches 3–5 implementation and verification

This release builds on the Batch 1/2 PostgreSQL schema and least-privilege roles. It adds no database migration. Apply the previous migration first if the database still uses the original schema.

## Batch 3 — Routing, API and telematics

Complete files are in `backend/ner/contracts.py`, `backend/ner/routing_engine.py`, `backend/ner/main.py`, `backend/ner/telematics_ws.py` and `backend/tools/benchmark_routes.py`.

- The graph reads unsimplified 2D WKB and rejects inconsistent node positions, invalid road geometry and lengths below the WGS84 endpoint distance. It finds the directed-reachable pair with minimum combined snap distance within 8 km of each endpoint. The response includes the snapped points and snapshot expiry.
- The viewport returns `{truncated, revision, roads}` and prioritizes blocked edges when representing each physical road. Its repeatable-read query must agree with the loaded snapshot. After checking for a 14,001st road, it returns up to 14,000. Inference scores only those returned candidates.
- A snapshot expires at the earliest active incident or weather deadline or after 120 seconds. Simulated truck plans reset on a new snapshot identity even when the database revision is unchanged. Scenario results use a bounded cache for one snapshot, keyed by revision, model digest and rain. Route and viewport inference share four worker slots, and admission waits up to 150 ms before a 503. If recent scored edges carry a different model digest, refresh weather and restart the API with the matching model.
- The status endpoint reports closed, elevated-risk and scored directed-road counts. `GET /api/v1/district-connectivity` returns one row per district ID and name, including when a selected route cannot be calculated.
- Incident submissions attach a road only when the edges within 120 m resolve to exactly one distinct physical key. Opposing directions under that key count once. An unmatched report is exposed as needing road review. The current review endpoint leaves an unresolved match untouched. For manual reconciliation, an authorized database operator must identify the correct road, set its physical key on the incident and clear `needs_road_review`, then a reviewer can verify the report. Repeated verification within a live validity window and repeated resolution return the current receipt without a revision increment.
- The benchmark excludes initial samples from warm percentiles and reports failures per corridor. Use `--username` for Caddy authentication. The optional `--cold-url` points to a separate, freshly started API with `NER_FLEET_ENABLED=false` to prevent the simulator from preloading the graph. For a cold p95 collect multiple separately prepared cold measurements.

## Batch 4 — Dashboard and offline PWA

Complete files are in `frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, and `frontend/src/{api.ts,Dashboard.tsx,MapCanvas.tsx,useTelematics.ts,FieldReporterPWA.tsx,db.ts,sw.ts,styles.css}`.

- MapLibre is pinned to 6.19.0 and the Workbox build's glob dependency is pinned to 14.0.2. The client validates REST envelopes and fleet frames at runtime. Route and road responses are associated with their request selections. The client reconnects when no valid fleet frame arrives for 20 seconds.
- Both route bounds participate in map fitting. Remote style requests abort when the network goes offline. Terrain controls distinguish a requested overlay from one applied to the active style.
- The field app keeps existing report drafts when upgrading IndexedDB. GPS results apply only to the location request that initiated them. Correcting a failed draft atomically replaces it with a new UUID. Each ordinary transient failure gets its own retry schedule. Gateway authorization failures or rate limits end the current batch.
- The active map pack points to one geography generation and is published only after the complete URL manifest has been downloaded and checked. A v1 unversioned cache must be downloaded again to gain verified-pack status. Uncached requests fail with 503 if the tile server is unreachable. The application-shell service worker routes only the dashboard and field form, so API documentation remains available directly through the gateway. FastAPI’s default interactive Swagger and ReDoc pages still load presentation assets from their CDNs. Raw OpenAPI is served directly.

## Batch 5 — Automated tests

The suite is in `backend/tests/test_audit_fixes.py` with `backend/requirements-test.txt` and `backend/pytest.ini`.

```sh
cd backend
python -m pip install -r requirements-test.txt
python -m pytest -q
```

Set `NER_TEST_DATABASE_URL` in the shell before the pytest command to enable the PostGIS integration cases. Use a dedicated test database with PostGIS enabled and a test role with permission to create temporary tables. The tests use transaction-scoped temporary tables and run the production API matching, replay and review paths. Without that environment variable, pytest runs the five database-free cases and explicitly skips the three PostGIS cases.

## Verification scope

- All eight pytest cases passed with PostGIS enabled through the PGlite TCP fixture. This fixture runs real spatial SQL and the live API code but does not replace a native PostgreSQL 16 deployment test.
- The production TypeScript and Vite build passed and generated a Workbox service worker with 23 precache entries. The final npm audit reported zero advisories.
- A Chromium check against the gateway and fixture verified route alternatives, the rainfall slider, independent district scores, fleet frames, separate road counts, 207 versioned cached tiles, offline tile misses returning 503, stale GPS rejection and photo report replay. The API docs endpoints were served through the gateway. A heartbeat-only socket test also verified that the client marks the feed stale and reconnects after the 20-second deadline.

The earlier release notes document Batch 1/2 checks. The full regional import and a latency run on that dataset require the live OSM and SRTMGL1 sources. Nothing in this release establishes a real regional routing SLA or validates the synthetic hazard model against field observations.
