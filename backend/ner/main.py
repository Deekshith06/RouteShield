import asyncio
import hashlib
import io
import json
import math
import os
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Annotated, Literal, TypeVar
from uuid import UUID

import asyncpg
import mapbox_vector_tile
from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path
from .journey import compare_journeys
from .road_network import directions, loaded, base_map
from .road_checks import confirmed_reports
from . import wide_map
from .planner_server import ASSETS, DIST, ENDPOINT, PILOT
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError
from starlette.types import ASGIApp, Message, Receive, Send, Scope

from .config import BOUNDS, GEOGRAPHY_LOCK, HUBS, RISK_ALERT, database_url
from .contracts import (Contract, DistrictScore, Feature, FeatureCollection, FleetFrame, IncidentInput,
                        IncidentReceipt, NetworkStatus, OfflineTileManifest, PointGeometry,
                        RoadViewport, RouteRequest, RouteResponse)
from .ml_hazard_model import load_model_with_digest
from .routing_engine import (GraphStore, RouteUnavailable, ScenarioCache, Snapshot, SnapshotUpdating,
                             compare, score_edges)
from .telematics_ws import Simulator

MAX_PHOTO = 900_000
WGS84_MAX_LAT = 85.05112878
TILE_MIN, TILE_MAX = 6, 10


@dataclass
class Runtime:
    pool: asyncpg.Pool
    graphs: GraphStore
    fleet: Simulator
    model: dict | None
    model_digest: str | None
    workers: asyncio.Semaphore
    scenario_cache: ScenarioCache | None = None


async def init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def fleet_enabled() -> bool:
    return os.getenv("NER_FLEET_ENABLED", "false").lower() == "true"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    wide_map.Service.offline_demo = os.getenv("ROUTESHIELD_OFFLINE", "false").lower() == "true"
    pool = await asyncpg.create_pool(database_url(), min_size=1, max_size=10, init=init_connection,
                                     command_timeout=60)
    async with pool:
        model, digest = await asyncio.to_thread(load_model_with_digest)
        store = GraphStore(pool,digest)
        fleet = Simulator(store, pool)
        app.state.runtime = Runtime(pool, store, fleet, model, digest, asyncio.Semaphore(4))
        worker = asyncio.create_task(fleet.run()) if fleet_enabled() else None
        try:
            yield
        finally:
            if worker is not None:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker


app = FastAPI(title="RouteShield NER", version="1.1.0", lifespan=lifespan)
app.mount("/planner", StaticFiles(directory=ASSETS, html=True), name="planner")
WEB_DIST = Path(os.getenv("ROUTESHIELD_DIST", str(DIST)))

if (WEB_DIST / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="web-assets")

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    @app.get("/map", include_in_schema=False)
    @app.get("/project", include_in_schema=False)
    @app.get("/dispatch", include_in_schema=False)
    @app.get("/operations", include_in_schema=False)
    @app.get("/field-report", include_in_schema=False)
    @app.get("/review", include_in_schema=False)
    def website():
        return FileResponse(WEB_DIST / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js", include_in_schema=False)
    @app.get("/manifest.webmanifest", include_in_schema=False)
    @app.get("/icon.svg", include_in_schema=False)
    @app.get("/icon-192.png", include_in_schema=False)
    @app.get("/icon-512.png", include_in_schema=False)
    def website_file(request: Request):
        path = WEB_DIST / request.url.path[1:]
        if not path.is_file():
            raise HTTPException(404, "Website asset not found")
        return FileResponse(path, headers={"Cache-Control": "no-cache"})


@app.get("/api/v1/capabilities")
def capabilities():
    return {"mode": "full", "fieldReports": True, "onlineLookups": not wide_map.Service.offline_demo,
            "fleetSimulation": fleet_enabled()}


@app.get("/api/v1/research")
def research_results():
    from .weather import research
    return research()


@app.get("/api/v1/places")
def places():
    return sorted(loaded()[2])


def map_lookup(fn,payload):
    try:
        return fn(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc
    except wide_map.ProviderError as exc:
        raise HTTPException(status_code=503,detail=str(exc)) from exc


@app.post("/api/v1/map/places")
def map_places(payload:dict):
    return map_lookup(wide_map.places,payload)


async def add_field_reports(result: dict) -> set[int]:
    blocked_ways = set()
    for route in result["routes"]:
        try:
            geom=json.dumps(dict(type="LineString",coordinates=route["geometry"]))
            reports=await runtime().pool.fetch("""
                SELECT i.incident_type, i.passability, r.osm_id, ST_AsGeoJSON(r.geom)::jsonb AS geometry
                FROM incidents AS i JOIN road_segments AS r USING (physical_key)
                WHERE i.verified AND NOT i.resolved AND NOT i.needs_road_review
                AND i.routing_valid_until > now()
                AND ST_DWithin(i.geom::geography,ST_SetSRID(ST_GeomFromGeoJSON($1),4326)::geography,35)
                """,geom,timeout=3)
            labels, way_ids = confirmed_reports(route["geometry"], reports)
            route["conditions"]["roadReports"] = labels
            blocked_ways.update(way_ids)
        except (asyncpg.PostgresError, OSError,RuntimeError,TimeoutError):
            route["conditions"]["roadReports"]=None
    return blocked_ways


@app.post("/api/v1/map/routes")
async def map_routes(payload:dict):
    payload = {k: v for k, v in payload.items() if k not in ("verifiedBlockedWayIds", "verified_blocked_ways")}
    result = await asyncio.to_thread(map_lookup, wide_map.directions, payload)
    blocked = await add_field_reports(result)
    if result.get("engine") != "regional" or not blocked:
        return result
    try:
        detour = await asyncio.to_thread(
            partial(wide_map.directions, verified_blocked_ways=blocked), {**payload, "engine": "regional"})
    except (ValueError, wide_map.ProviderError):
        detour = None
    if detour is not None:
        await add_field_reports(detour)
        for route in detour["routes"]:
            checks = route["conditions"]
            reports = checks["roadReports"]
            if reports is not None and not checks.get("mappedRoads") and not checks.get("priorRoadRestrictions") and not any(
                report.endswith(" · blocked") for report in reports
            ):
                note = "A verified blockage prompted a new search excluding the entire matched OSM way or ways."
                detour["routingNote"] = " ".join(filter(None, (detour.get("routingNote"), note)))
                return detour
    note = "A second search could not verify a detour around the reported blockage. Review the original candidates."
    result["routingNote"] = " ".join(filter(None, (result.get("routingNote"), note)))
    return result


@app.get("/api/v1/dispatch/map")
def road_map():
    return Response(json.dumps(base_map()),media_type="application/json",headers={"X-RouteShield-GIS":"available"})


@app.post("/api/v1/directions")
def calculate_directions(payload:dict):
    try:
        return directions(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get("/api/v1/dispatch/pilot")
def dispatch_pilot():
    return Response(PILOT.read_bytes(), media_type="application/json", headers={"X-RouteShield-GIS":"available"})


@app.post(ENDPOINT)
def journey_comparison(payload: dict):
    try:
        return compare_journeys(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def runtime() -> Runtime:
    return app.state.runtime


def allows_origin(origin: str | None, host: str | None) -> bool:
    if origin is None:
        return True
    configured = os.getenv("NER_PUBLIC_ORIGIN")
    allowed = {configured} if configured else {f"http://{host}", f"https://{host}"}
    return origin in allowed


@app.middleware("http")
async def guard_incident_write(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    if request.method in {"POST", "PATCH"} and request.url.path.startswith("/api/v1/incidents"):
        if not allows_origin(request.headers.get("origin"), request.headers.get("host")):
            return Response(status_code=403)
    return await call_next(request)


class IncidentUploadLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] != "http" or scope["method"] != "POST"
                or scope["path"].rstrip("/") != "/api/v1/incidents"):
            await self.app(scope, receive, send)
            return
        limit = MAX_PHOTO + 24_000
        length = next((value for key, value in scope["headers"] if key == b"content-length"), None)
        if length is not None:
            if not length.isdigit():
                await Response(status_code=400)(scope, receive, send)
                return
            if len(length) > 9 or int(length) > limit:
                await Response(status_code=413)(scope, receive, send)
                return

        body: bytearray | None = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                await Response(status_code=413)(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        async def replay() -> Message:
            nonlocal body
            if body is None:
                return await receive()
            data = bytes(body)
            body = None
            return {"type": "http.request", "body": data, "more_body": False}

        await self.app(scope, replay, send)


app.add_middleware(IncidentUploadLimit)


T = TypeVar("T")


async def bounded_work(operation: Callable[[], T]) -> T:
    gate = runtime().workers
    try:
        await asyncio.wait_for(gate.acquire(), timeout=0.15)
    except TimeoutError as exc:
        raise HTTPException(503, "Routing service is busy; retry shortly", headers={"Retry-After": "1"}) from exc
    task = asyncio.create_task(asyncio.to_thread(operation))

    def release(finished: asyncio.Task[T]) -> None:
        gate.release()
        if not finished.cancelled():
            finished.exception()

    task.add_done_callback(release)
    # A disconnected caller must not release the slot while its thread still runs.
    return await asyncio.shield(task)


@app.get("/api/v1/status", response_model=NetworkStatus)
async def status() -> NetworkStatus:
    state = runtime()
    row = await state.pool.fetchrow("""
      SELECT (SELECT revision FROM graph_revision) AS revision,
             (SELECT value FROM geography_generation) AS geography_generation,
             count(*) AS edges, count(*) FILTER (WHERE blocked) AS closed_edges,
             count(*) FILTER (WHERE NOT blocked AND risk_score >= $1::double precision AND hazard_model_sha256=$2
               AND weather_at > transaction_timestamp() - interval '3 hours') AS elevated_edges,
             count(*) FILTER (WHERE risk_score IS NOT NULL AND hazard_model_sha256=$2
               AND weather_at > transaction_timestamp() - interval '3 hours') AS scored_edges,
             count(*) FILTER (WHERE soil_saturation_index IS NOT NULL
               AND weather_at > transaction_timestamp() - interval '3 hours') AS fresh_wetness,
             count(*) FILTER (WHERE risk_score IS NOT NULL
               AND weather_at > transaction_timestamp() - interval '3 hours'
               AND hazard_model_sha256 IS NOT NULL AND hazard_model_sha256 <> $2::text) AS model_mismatches,
             max(weather_at) AS weather_at
      FROM effective_road_segments
    """, RISK_ALERT, state.model_digest)
    values = dict(row)
    wetness = values.pop("fresh_wetness")
    mismatches = values.pop("model_mismatches")
    return NetworkStatus(**values, hubs=HUBS, risk_alert=RISK_ALERT,
                         model_loaded=state.model is not None, weather_fresh=wetness > 0,
                         scenario_available=state.model is not None and wetness > 0 and values["scored_edges"] > 0 and mismatches == 0)


def scenario_model(state: Runtime, snapshot: Snapshot) -> tuple[dict, str]:
    if state.model is None or state.model_digest is None:
        raise RouteUnavailable("Train the hazard model before using simulated rainfall")
    if snapshot.model_digests - {state.model_digest}:
        raise RouteUnavailable("Weather scores use a different model. Refresh weather and restart the API.")
    if not any(edge.saturation is not None and edge.risk is not None for edge in snapshot.edges.values()):
        raise RouteUnavailable("Refresh weather before simulating rainfall. No fresh observations are available in the fitted coverage.")
    return state.model, state.model_digest


@app.post("/api/v1/route", response_model=RouteResponse)
async def route(request: RouteRequest) -> RouteResponse:
    try:
        state = runtime()
        snapshot = await state.graphs.get()
        rain = request.simulation_rain_mm
        if rain is None:
            return await bounded_work(lambda: compare(snapshot, request))
        model, digest = scenario_model(state, snapshot)
        if state.scenario_cache is None or state.scenario_cache.snapshot is not snapshot:
            state.scenario_cache = ScenarioCache(snapshot)
        cache = state.scenario_cache
        return await bounded_work(lambda: compare(snapshot, request, cache.evaluate(
            snapshot.revision, digest, rain, model,
        )))
    except SnapshotUpdating as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except RouteUnavailable as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.get("/api/v1/district-connectivity", response_model=list[DistrictScore])
async def districts() -> list[DistrictScore]:
    try:
        return (await runtime().graphs.get()).districts
    except SnapshotUpdating as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except RouteUnavailable as exc:
        if str(exc) == "The road network has not been imported":
            return []
        raise HTTPException(503, detail=str(exc)) from exc


ROAD_VIEWPORT_SQL = """
    SELECT DISTINCT ON (physical_key) id, physical_key FROM effective_road_segments
    WHERE geom && ST_MakeEnvelope($1,$2,$3,$4,4326)
    ORDER BY physical_key, blocked DESC,
      CASE WHEN weather_at > transaction_timestamp() - interval '3 hours' THEN risk_score END DESC NULLS LAST,
      id LIMIT 14001
"""


@app.get("/api/v1/roads", response_model=RoadViewport)
async def roads(west: Annotated[float, Query(ge=-180, le=180)],
                south: Annotated[float, Query(ge=-90, le=90)],
                east: Annotated[float, Query(ge=-180, le=180)],
                north: Annotated[float, Query(ge=-90, le=90)],
                rain: Annotated[float | None, Query(ge=0, le=250)] = None) -> RoadViewport:
    if west >= east or south >= north:
        raise HTTPException(422, "Supply an ordered viewport")
    state = runtime()
    try:
        for _ in range(3):
            snapshot = await state.graphs.get()
            async with state.pool.acquire() as conn:
                async with conn.transaction(isolation="repeatable_read", readonly=True):
                    values = await conn.fetchrow(
                        "SELECT revision, transaction_timestamp() AS now FROM graph_revision"
                    )
                    if values["revision"] != snapshot.revision or values["now"] >= snapshot.valid_until:
                        continue
                    rows = await conn.fetch(ROAD_VIEWPORT_SQL, west, south, east, north)
                    break
        else:
            raise SnapshotUpdating("Road graph is updating; retry shortly")
    except SnapshotUpdating as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except RouteUnavailable as exc:
        if str(exc) == "The road network has not been imported":
            return RoadViewport(truncated=False,
                revision=await state.pool.fetchval("SELECT revision FROM graph_revision"),
                roads=FeatureCollection(features=[]))
        raise HTTPException(503, detail=str(exc)) from exc
    selected = [snapshot.edges[row["id"]] for row in rows[:14_000]]
    scores = None
    if rain is not None:
        try:
            model, _ = scenario_model(state, snapshot)
        except RouteUnavailable as exc:
            raise HTTPException(422, detail=str(exc)) from exc
        if selected:
            scores = await bounded_work(lambda: score_edges(model, selected, rain))
    features = [edge.feature(scores[edge.id] if scores is not None else edge.risk) for edge in selected]
    return RoadViewport(truncated=len(rows) > 14_000, revision=snapshot.revision,
                        roads=FeatureCollection(features=features))


@app.get("/api/v1/incidents", response_model=FeatureCollection)
async def get_incidents() -> FeatureCollection:
    rows = await runtime().pool.fetch("""
      SELECT id,ST_X(geom) AS lon,ST_Y(geom) AS lat,incident_type,severity,passability,
         verified,physical_key IS NOT NULL AS matched,
         (needs_road_review OR physical_key IS NULL) AS needs_road_review
      FROM incidents WHERE NOT resolved ORDER BY received_at DESC LIMIT 500
    """)
    return FeatureCollection(features=[
        Feature(geometry=PointGeometry(coordinates=(row["lon"], row["lat"])),
                properties={"id": str(row["id"]), "incident_type": row["incident_type"],
                 "severity": row["severity"], "passability": row["passability"],
                 "verified": row["verified"], "matched": row["matched"],
                 "needs_road_review": row["needs_road_review"]}) for row in rows
    ])


def validate_photo(data: bytes) -> None:
    if len(data) > MAX_PHOTO:
        raise HTTPException(413, "The compressed photograph exceeds 900 KB")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
            if image.width * image.height > 4_000_000:
                raise ValueError("JPEG pixel count exceeds the upload limit")
            image.load()
    except (ValueError, UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "Submit a valid compressed JPEG photograph") from exc


@app.post("/api/v1/incidents", response_model=IncidentReceipt)
async def create_incident(report: Annotated[str, Form()],
                          photo: Annotated[UploadFile | None, File()] = None) -> IncidentReceipt:
    try:
        data = IncidentInput.model_validate_json(report)
    except ValidationError as exc:
        raise HTTPException(422, json.loads(exc.json(include_url=False))) from exc
    west, south, east, north = BOUNDS
    lon, lat = data.position.lon, data.position.lat
    if not (west <= lon <= east and south <= lat <= north):
        raise HTTPException(422, "Report coordinates are outside the imported NER area")
    if data.reported_at > datetime.now(UTC) + timedelta(minutes=10):
        raise HTTPException(422, "The device clock is more than 10 minutes ahead")
    image = await photo.read(MAX_PHOTO + 1) if photo is not None else None
    if image is not None:
        await asyncio.to_thread(validate_photo, image)
    digest = hashlib.sha256(data.model_dump_json().encode() + (image or b"")).hexdigest()
    async with runtime().pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock_shared($1::bigint)", GEOGRAPHY_LOCK)
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1::text,42))", str(data.id))
            prior = await conn.fetchrow("SELECT physical_key,verified,payload_hash FROM incidents WHERE id=$1", data.id)
            if prior is None:
                await conn.execute("""
              INSERT INTO incidents(id,geom,physical_key,incident_type,severity,passability,reported_at,photo,payload_hash)
              SELECT $1,p.geom,r.physical_key,$4,$5,$6,$7,$8,$9
              FROM (SELECT ST_SetSRID(ST_MakePoint($2,$3),4326) AS geom) p
              LEFT JOIN LATERAL (
                SELECT min(candidates.physical_key) AS physical_key
                FROM (
                    SELECT physical_key FROM road_segments
                    WHERE ST_DWithin(geom::geography, p.geom::geography, 120)
                    GROUP BY physical_key
                ) candidates
                HAVING count(*) = 1
              ) r ON true ON CONFLICT(id) DO NOTHING
            """, data.id, lon, lat, data.incident_type, data.severity, data.passability,
                data.reported_at, image, digest)
            row = prior or await conn.fetchrow("SELECT physical_key,verified,payload_hash FROM incidents WHERE id=$1", data.id)
            if row["payload_hash"] != digest:
                raise HTTPException(409, "This report ID is already bound to a different payload")
            revision = await conn.fetchval("SELECT revision FROM graph_revision")
    return IncidentReceipt(id=data.id, matched=row["physical_key"] is not None, verified=row["verified"],
                           revision=revision)


class Review(Contract):
    action: Literal["verify", "resolve"]


@app.patch("/api/v1/incidents/{report_id}", response_model=IncidentReceipt)
async def review_incident(report_id: UUID, request: Review,
                          x_review_token: Annotated[str | None, Header()] = None) -> IncidentReceipt:
    token = os.getenv("NER_REVIEW_TOKEN")
    if not token or not x_review_token or not secrets.compare_digest(token.encode("utf-8"), x_review_token.encode("utf-8")):
        raise HTTPException(403, "Review credentials are required")
    async with runtime().pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow("""
                SELECT physical_key, verified, resolved, needs_road_review,
                       COALESCE(routing_valid_until > transaction_timestamp(), false) AS active
                FROM incidents WHERE id=$1 FOR UPDATE
            """, report_id)
            if row is None:
                raise HTTPException(404, "Unknown report")
            should_update = not row["resolved"] and (
                request.action == "resolve" or
                (row["physical_key"] is not None and not row["needs_road_review"] and not row["active"])
            )
            if should_update:
                row = await conn.fetchrow("""
                    UPDATE incidents SET verified=verified OR $2='verify',resolved=resolved OR $2='resolve'
                    WHERE id=$1 RETURNING physical_key,verified
                """, report_id, request.action)
            revision = await conn.fetchval("SELECT revision FROM graph_revision")
    return IncidentReceipt(id=report_id, matched=row["physical_key"] is not None,
                           verified=row["verified"], revision=revision)


def tile_at(lon: float, lat: float, z: int) -> tuple[int, int]:
    count = 1 << z
    lat = max(-WGS84_MAX_LAT, min(WGS84_MAX_LAT, lat))
    return (math.floor((lon + 180) / 360 * count),
            math.floor((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * count))


def tile_limits(z: int) -> tuple[int, int, int, int]:
    west, south, east, north = BOUNDS
    min_x, min_y = tile_at(west, north, z)
    max_x, max_y = tile_at(east, south, z)
    return min_x, min_y, max_x, max_y


@app.get("/api/v1/offline-tiles", response_model=OfflineTileManifest)
async def offline_tiles() -> OfflineTileManifest:
    state = await runtime().pool.fetchrow("""
        SELECT value, EXISTS(SELECT 1 FROM road_segments) AS has_roads FROM geography_generation
    """)
    if not state["has_roads"]:
        raise HTTPException(503, "Import the real corridor geography before downloading offline coverage")
    urls = []
    for z in range(TILE_MIN, TILE_MAX + 1):
        left, top, right, bottom = tile_limits(z)
        urls.extend(f"/api/v1/tiles/{z}/{x}/{y}.pbf"
                    for x in range(left, right + 1) for y in range(top, bottom + 1))
    return OfflineTileManifest(generation=state["value"], bounds=BOUNDS, urls=urls)


@app.get("/api/v1/tiles/{z}/{x}/{y}.pbf")
async def vector_tile(z: int, x: int, y: int, generation: Annotated[int | None, Query(ge=0)] = None) -> Response:
    if not TILE_MIN <= z <= TILE_MAX:
        return Response(content=b"", media_type="application/x-protobuf")
    left, top, right, bottom = tile_limits(z)
    if not (left <= x <= right and top <= y <= bottom):
        return Response(content=b"", media_type="application/x-protobuf")
    async with runtime().pool.acquire() as conn:
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            if generation is not None and generation != await conn.fetchval(
                "SELECT value FROM geography_generation WHERE singleton"
            ):
                raise HTTPException(409, "Map pack version changed; download the new manifest")
            rows = await conn.fetch("""
              WITH envelope AS (SELECT ST_TileEnvelope($1,$2,$3) AS b),
              tile AS (
                SELECT b, ((ST_XMax(b)-ST_XMin(b))/4096) AS resolution,
                  ST_Expand(b,(ST_XMax(b)-ST_XMin(b))/64) AS clipping
                FROM envelope
              ), raw AS (
                SELECT r.highway_type, t.b, ST_CollectionExtract(
                  ST_Intersection(ST_Simplify(ST_Transform(r.geom,3857), t.resolution), t.clipping), 2) AS geom
                FROM road_segments r CROSS JOIN tile t
                WHERE r.geom && ST_Transform(t.clipping,4326)
                  AND (r.source<r.target OR NOT EXISTS (
                    SELECT 1 FROM road_segments rev
                    WHERE rev.physical_key=r.physical_key AND rev.source<rev.target))
              )
              SELECT highway_type, ST_AsBinary(geom) AS wkb,
                 ST_XMin(b) AS west, ST_YMin(b) AS south, ST_XMax(b) AS east, ST_YMax(b) AS north
              FROM raw WHERE NOT ST_IsEmpty(geom)
            """, z, x, y)
    data = await asyncio.to_thread(encode_tile, rows) if rows else b""
    return Response(content=data, media_type="application/x-protobuf",
                    headers={"Cache-Control": "private, max-age=300"})


def encode_tile(rows: list[asyncpg.Record]) -> bytes:
    extent = tuple(rows[0][key] for key in ("west", "south", "east", "north"))
    features = [{"geometry": row["wkb"], "properties": {"highway": row["highway_type"]}}
                for row in rows]
    return mapbox_vector_tile.encode({"name": "roads", "features": features},
                                    default_options={"quantize_bounds": extent})


@app.websocket("/ws/telematics")
async def telematics(websocket: WebSocket) -> None:
    if not allows_origin(websocket.headers.get("origin"), websocket.headers.get("host")):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    fleet = runtime().fleet
    queue: asyncio.Queue[FleetFrame] = asyncio.Queue(maxsize=1)
    fleet.subscribers.add(queue)
    incoming = asyncio.create_task(websocket.receive())
    try:
        if fleet.frame:
            await asyncio.wait_for(websocket.send_text(fleet.frame.model_dump_json()), timeout=5)
        while True:
            outgoing = asyncio.create_task(queue.get())
            try:
                done, _ = await asyncio.wait({incoming, outgoing}, timeout=25,
                                             return_when=asyncio.FIRST_COMPLETED)
                if incoming in done:
                    if incoming.result()["type"] == "websocket.disconnect":
                        break
                    incoming = asyncio.create_task(websocket.receive())
                if outgoing in done:
                    await asyncio.wait_for(websocket.send_text(outgoing.result().model_dump_json()), timeout=5)
                elif not done:
                    await asyncio.wait_for(websocket.send_json({"type": "heartbeat"}), timeout=5)
            finally:
                outgoing.cancel()
                await asyncio.gather(outgoing, return_exceptions=True)
    except (RuntimeError, TimeoutError, OSError, WebSocketDisconnect):
        pass
    finally:
        fleet.subscribers.discard(queue)
        incoming.cancel()
        await asyncio.gather(incoming, return_exceptions=True)
