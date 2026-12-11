import asyncio
import json
import math
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import httpx
import pytest
from pydantic import ValidationError
from shapely.geometry import LineString

from ner import main
from ner.contracts import Feature
from ner.ml_hazard_model import parse_weather
from ner.routing_engine import GEOD, RouteUnavailable, SnapshotRow, build_snapshot


def test_open_meteo_anchor_is_latest_completed_hour() -> None:
    anchor = datetime(2026, 8, 1, 8, tzinfo=UTC)
    times = [anchor + timedelta(hours=hour) for hour in range(-73, 26)]
    precip = [42.0 if time == anchor else 17.0 if time == anchor-timedelta(hours=24) else 0.0 for time in times]
    payload = {"hourly": {"time": [time.isoformat() for time in times], "precipitation": precip}}
    past, future, wetness = parse_weather(payload, anchor)
    assert past == 42.0
    assert future == 0.0
    assert wetness == pytest.approx(1 - math.exp(-17 / 85))


def edge_row(edge_id: int = 1, length: float | None = None) -> SnapshotRow:
    start, finish = (91.70, 26.10), (91.71, 26.10)
    geodesic = GEOD.inv(*start, *finish)[2]
    return {
        "id": edge_id, "source": 10, "target": 20, "length_m": geodesic if length is None else length,
        "base_speed_kmh": 40.0, "slope_deg": 10.0, "soil_saturation_index": None, "risk_score": None,
        "blocked": False, "single_lane": False, "physical_key": "test-road",
        "district": None, "district_id": None, "name": None, "highway_ref": None,
        "weather_at": None, "hazard_model_sha256": None, "geom_wkb": LineString([start, finish]).wkb,
    }


def test_snapshot_rejects_edge_shorter_than_endpoint_geodesic() -> None:
    edge = edge_row()
    edge["length_m"] -= 0.01
    with pytest.raises(RouteUnavailable, match="Geodesic length bound"):
        build_snapshot([edge], 1, datetime.now(UTC))


def test_valid_geodesic_routes_and_closed_edges_remain_excluded() -> None:
    edge = edge_row()
    snapshot = build_snapshot([edge], 2, datetime.now(UTC))
    assert [segment.id for segment in snapshot.path(10, 20, 12)] == [1]
    assert snapshot.connected_pair((91.70, 26.10), (91.71, 26.10)) == (10, 20)
    with pytest.raises(RouteUnavailable, match="No passable route"):
        snapshot.path(20, 10, 0)
    edge["blocked"] = True
    closed = build_snapshot([edge], 3, datetime.now(UTC))
    with pytest.raises(RouteUnavailable):
        closed.connected_pair((91.70, 26.10), (91.71, 26.10))


def test_snapshot_uses_earliest_expiry() -> None:
    as_of = datetime(2026, 8, 1, 8, tzinfo=UTC)
    edge = edge_row()
    edge["weather_at"] = as_of - timedelta(hours=3) + timedelta(seconds=25)
    edge["risk_score"] = 0.71
    edge["soil_saturation_index"] = 0.5
    expiry = as_of + timedelta(seconds=14)
    assert build_snapshot([edge], 2, as_of, expiry).valid_until == expiry
    fresh = build_snapshot([edge], 2, as_of)
    assert fresh.valid_until == as_of + timedelta(seconds=25)
    stale = build_snapshot([edge], 2, fresh.valid_until)
    assert stale.edges[1].risk is None
    assert stale.generation != fresh.generation


def test_geojson_geometry_discriminates_point_and_line() -> None:
    with pytest.raises(ValidationError):
        Feature.model_validate({
            "geometry": {"type": "Point", "coordinates": [[91.7, 26.1], [92.0, 26.2]]},
            "properties": {},
        })
    with pytest.raises(ValidationError):
        Feature.model_validate({
            "geometry": {"type": "LineString", "coordinates": [[91.7, 26.1]]},
            "properties": {},
        })


class SingleConnectionPool:
    def __init__(self, connection: asyncpg.Connection) -> None:
        self.connection = connection

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[asyncpg.Connection]:
        yield self.connection

    async def fetch(self, query, *args, **kwargs):
        return await self.connection.fetch(query, *args, **kwargs)


@asynccontextmanager
async def incident_fixture(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[httpx.AsyncClient, asyncpg.Connection]]:
    database = os.getenv("NER_TEST_DATABASE_URL")
    if not database:
        pytest.skip("Set NER_TEST_DATABASE_URL to run the PostGIS integration tests")
    connection = await asyncpg.connect(database, timeout=10, command_timeout=10)
    try:
        if not await connection.fetchval("SELECT EXISTS(SELECT FROM pg_extension WHERE extname='postgis')"):
            pytest.fail("NER_TEST_DATABASE_URL must reference a database with PostGIS enabled")
        async with connection.transaction():
            await connection.execute("""
                CREATE TEMP TABLE road_segments(
                    id bigint PRIMARY KEY, physical_key text, geom geometry(LineString,4326)
                ) ON COMMIT DROP;
                CREATE INDEX ON road_segments USING gist((geom::geography));
                CREATE TEMP TABLE incidents(
                    id uuid PRIMARY KEY, geom geometry(Point,4326), physical_key text, incident_type text,
                    severity int, passability text, reported_at timestamptz, photo bytea, payload_hash text,
                    verified boolean NOT NULL DEFAULT false, resolved boolean NOT NULL DEFAULT false,
                    needs_road_review boolean NOT NULL DEFAULT false, routing_valid_until timestamptz
                ) ON COMMIT DROP;
                CREATE TEMP TABLE graph_revision(revision bigint) ON COMMIT DROP;
                INSERT INTO graph_revision VALUES (7);
            """)
            await connection.execute("""
                CREATE OR REPLACE FUNCTION pg_temp.fixture_revision() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    UPDATE pg_temp.graph_revision SET revision=revision+1;
                    RETURN NULL;
                END $$;
                CREATE TRIGGER fixture_revision AFTER INSERT OR UPDATE ON incidents
                FOR EACH STATEMENT EXECUTE FUNCTION pg_temp.fixture_revision();
            """)
            monkeypatch.setattr(main, "runtime", lambda: SimpleNamespace(pool=SingleConnectionPool(connection)))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                         base_url="http://testserver") as client:
                yield client, connection
    finally:
        if os.getenv("NER_TEST_PGLITE_SOCKET") == "1":
            # The optional PGlite TCP adapter can keep the graceful close pending.
            connection.terminate()
        else:
            await connection.close(timeout=5)


def report() -> dict[str, object]:
    return {"id": str(uuid4()), "position": {"lon": 91.7, "lat": 26.1},
            "incident_type": "landslide", "severity": 4, "passability": "blocked",
            "reported_at": datetime.now(UTC).isoformat()}


@pytest.mark.postgis
def test_verified_reports_query_excludes_parallel_and_expired_reports(monkeypatch):
    async def exercise():
        async with incident_fixture(monkeypatch) as (_, conn):
            await main.init_connection(conn)
            await conn.execute("""
                ALTER TABLE road_segments ADD COLUMN osm_id bigint[];
                INSERT INTO road_segments VALUES
                  (1,'on_route',ST_GeomFromText('LINESTRING(91.70 26.1,91.71 26.1)',4326),ARRAY[101]),
                  (2,'parallel',ST_GeomFromText('LINESTRING(91.70 26.1001,91.71 26.1001)',4326),ARRAY[102]);
                INSERT INTO incidents(id,geom,physical_key,incident_type,passability,verified,routing_valid_until)
                SELECT gen_random_uuid(),ST_LineInterpolatePoint(geom,0.5),physical_key,'flood','blocked',true,now()+interval '1 hour'
                FROM road_segments;
            """)
            result={"routes":[{"geometry":[[91.7,26.1],[91.71,26.1]],"conditions":{}}]}
            assert await main.add_field_reports(result)=={101}
            assert result["routes"][0]["conditions"]["roadReports"]==["flood · blocked"]
            await conn.execute("UPDATE incidents SET routing_valid_until=now()-interval '1 hour' WHERE physical_key='on_route'")
            assert await main.add_field_reports(result)==set()
            assert result["routes"][0]["conditions"]["roadReports"]==[]
    asyncio.run(exercise())


async def submit(client: httpx.AsyncClient, payload: dict[str, object]) -> httpx.Response:
    return await client.post("/api/v1/incidents", files={"report": (None, json.dumps(payload))})


@pytest.mark.postgis
def test_distinct_parallel_roads_leave_incident_unmatched(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exercise() -> None:
        async with incident_fixture(monkeypatch) as (client, connection):
            await connection.execute("""
                INSERT INTO road_segments VALUES
                  (1,'a',ST_GeomFromText('LINESTRING(91.699 26.1,91.701 26.1)',4326)),
                  (2,'b',ST_GeomFromText('LINESTRING(91.699 26.1003,91.701 26.1003)',4326)),
                  (3,'a',ST_GeomFromText('LINESTRING(91.701 26.1,91.699 26.1)',4326));
            """)
            response = await submit(client, report())
            assert response.status_code == 200, response.text
            assert response.json()["matched"] is False
            rows = await connection.fetch("SELECT physical_key FROM incidents")
            assert len(rows) == 1 and rows[0]["physical_key"] is None
            await connection.execute("DELETE FROM road_segments WHERE physical_key='b'")
            unique = await submit(client, report())
            assert unique.status_code == 200, unique.text
            assert unique.json()["matched"] is True
            assert await connection.fetchval("SELECT count(*) FROM incidents WHERE physical_key='a'") == 1

    asyncio.run(exercise())


@pytest.mark.postgis
def test_uuid_replay_is_idempotent_and_changed_content_is_409(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exercise() -> None:
        async with incident_fixture(monkeypatch) as (client, connection):
            payload = report()
            first = await submit(client, payload)
            assert first.status_code == 200, first.text
            assert first.json()["revision"] == 8
            replay = await submit(client, payload)
            assert replay.status_code == 200 and replay.json() == first.json()
            changed = await submit(client, {**payload, "severity": 5})
            assert changed.status_code == 409, changed.text
            assert await connection.fetchval("SELECT count(*) FROM incidents") == 1
            assert await connection.fetchval("SELECT revision FROM graph_revision") == 8
            assert await connection.fetchval("SELECT length(payload_hash) FROM incidents") == 64

    asyncio.run(exercise())


@pytest.mark.postgis
def test_resolved_incident_review_is_a_no_op(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exercise() -> None:
        monkeypatch.setenv("NER_REVIEW_TOKEN", "test-only-review-token")
        async with incident_fixture(monkeypatch) as (client, connection):
            payload = report()
            receipt = await submit(client, payload)
            assert receipt.status_code == 200
            url = f"/api/v1/incidents/{payload['id']}"
            headers = {"X-Review-Token": "test-only-review-token"}
            resolved = await client.patch(url, json={"action": "resolve"}, headers=headers)
            assert resolved.status_code == 200, resolved.text
            repeated = await client.patch(url, json={"action": "resolve"}, headers=headers)
            assert repeated.status_code == 200 and repeated.json() == resolved.json()
            assert await connection.fetchval("SELECT revision FROM graph_revision") == 9

    asyncio.run(exercise())
