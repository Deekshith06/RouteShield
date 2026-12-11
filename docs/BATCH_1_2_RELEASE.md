# Batches 1 and 2 source release

This page records the Batch 1/2 milestone. The [Batch 3–5 release guide](BATCHES_3_5_RELEASE.md) describes the subsequent implementation.

## Complete changed files

| Batch | Files |
|---|---|
| Database and gateway | `compose.yaml`, `.env.example`, `backend/schema.sql`, `backend/database/roles.sql`, `backend/database/20-roles.sh`, `backend/migrations/001_batches_1_2.sql`, `frontend/Caddyfile`, `frontend/Dockerfile` |
| Compatibility and configuration | `backend/ner/config.py`, `backend/ner/models.py`, `backend/ner/main.py`, `backend/ner/routing_engine.py` |
| Data and scoring | `backend/ner/data_files.py`, `backend/ner/ingest_ner_geodata.py`, `backend/ner/ml_hazard_model.py` |
| Operating notes | `README.md`, `docs/CAPSTONE.md`, `docs/BATCH_1_2_RELEASE.md` |

## Database and gateway behavior

- PostgreSQL retains a bootstrap account for schema provisioning. The API uses `ner_web`, the geography CLI uses `ner_ingest` and the weather CLI uses `ner_weather`. The two pipeline roles can use temporary tables. The API cannot write the graph revision directly or read incident photos. Weather cannot change physical road closure flags. Only the ingest role can advance the geography generation.
- The graph revision trigger is a schema-qualified SECURITY DEFINER function with a restricted search path. Caddy authenticates the application, API routes and WebSocket handshakes. It caps incident uploads at 924,000 bytes. The API enforces the same limit even when called directly without Content-Length.
- The effective-road view applies a mapped report only after review, and for six hours after verification or renewal. Resolution removes the report's effect. Administrative blocks remain independent. The six-hour window is a policy choice. When an old physical road key disappears on import, its active report is flagged and its impact is suspended. An unmatched administrative closure is retained in `orphaned_road_closures` for reconciliation.
- Weather reads edge features and their geography generation together. After fetching weather and scoring outside that read transaction, it takes a shared advisory transaction lock and verifies the generation before writing. A strictly newer request time wins. Each score carries the digest of the exact model bytes loaded for that run.
- The import now preserves unsimplified OSM segments. Terrain coverage below 80% yields a nullable slope and an unscored hazard, and valid weather observations can still be stored. DEM, district and model files are validated before atomic publication.

## Migrating an existing Compose database

Use the original PostgreSQL bootstrap credentials for an existing volume. For the original default setup, set `NER_DB_BOOTSTRAP_USER=ner` in `.env` and keep its original `POSTGRES_PASSWORD`. Back up the volume before proceeding. Stop the API, web and weather services so they cannot serve a partially upgraded dataset.

```sh
docker compose --profile weather stop api web weather
docker compose up -d db
docker compose exec db sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /opt/ner/migrations/001_batches_1_2.sql && sh /docker-entrypoint-initdb.d/20-roles.sh'
```

The migration is one-time. If the migration commits and role provisioning fails, correct the credentials and run `sh /docker-entrypoint-initdb.d/20-roles.sh` inside the database container. Restart the database service if you add or change its configured bootstrap environment. Existing scores are cleared because they lack model and generation provenance. Existing incident records are retained, with no routing validity until a reviewer renews verification. The unsimplified reimport changes the identity of many former simplified edges. Review flagged incidents and unreconciled administrative closures before using the migrated network for routing. Batch 3 will add the matching and routing-side enforcement needed for the completed release.

## Scope and verification

This archive completes the requested Batches 1 and 2. Batches 3 through 5 remain pending. In particular, the SQL view expires reviewed closures at their deadlines, but the existing in-memory graph can still hold a snapshot for up to 120 seconds. The API also still uses the existing nearest-road selection and loads the scenario model at startup. The notification, frontend dependency and pytest changes are scheduled in the later batches.

Verification performed for this archive:

| Check | Result |
|---|---|
| Fresh schema and v1 migration | Applied in a PostgreSQL-compatible PostGIS fixture, including the least-privilege grants, graph revision trigger, verification/expiry behavior and re-review flags. |
| Gateway | Caddy 2.10.2 validated and served the configuration. The fixture tested 401 for missing credentials, proxy authorization-header stripping, acceptance at 924,000 bytes and rejection at 924,001 bytes. |
| Python API | Compiled and imported the changed modules, generated OpenAPI, checked DSN escaping, and exercised chunked multipart validation and the 413 body cap. |
| Import transaction | Executed a road replacement using the ingest role in the fixture. The geography generation advanced, a disappeared road match was flagged, a direct closure was recorded for reconciliation and replaced edges lost old scores. |
| Terrain and weather | Tested one-arc-second DEM geometry checks, failed atomic-write preservation, 71 district records in a previously retrieved ADM2 dataset, the end-of-hour boundary, malformed-cell isolation, staged scoring with nullable terrain, model digest loading, newer-request precedence and generation mismatch rejection. |
| Full deployment | Docker was unavailable in the test environment. The PostGIS fixture used its supported stage-insert path because its socket adapter does not implement PostgreSQL binary COPY. The actual Docker deployment, pgRouting installation, and complete authenticated SRTMGL1 and Overpass region import were not exercised. |

