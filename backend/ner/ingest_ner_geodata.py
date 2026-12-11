import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import asyncpg
import httpx
import numpy as np
import osmnx as ox
import rasterio
from affine import Affine
from rasterio.io import DatasetReader
from pyproj import Geod
from shapely import from_wkb, union_all
from shapely.geometry import LineString, MultiPolygon, box, shape

from .config import BOUNDS, DATA, GEOGRAPHY_LOCK, MIN_TERRAIN_COVERAGE, database_url
from .data_files import atomic_data_file
from .ml_hazard_model import load_model_with_digest, refresh

DEM_API = "https://portal.opentopography.org/API/globaldem"
DISTRICT_API = "https://www.geoboundaries.org/api/current/gbOpen/IND/ADM2/"
ROAD_FILTER = (
    '["highway"~"^(motorway|trunk|primary|secondary|tertiary)(_link)?$"]'
    '["area"!="yes"]["access"!~"^(no|private)$"]["motor_vehicle"!="no"]["motorcar"!="no"]'
)
GEOD = Geod(ellps="WGS84")
CORRIDOR_REF = r'NH[ -]?(6|27|29)([^0-9]|$)'


TILE_PAD = 0.01
ARCSECOND = 1 / 3600
LOG = logging.getLogger(__name__)


class RoadRecord(NamedTuple):
    source: int
    target: int
    edge_key: int
    osm_id: list[int]
    physical_key: str
    name: str | None
    highway_type: str
    highway_ref: str | None
    wkb: bytes
    length_m: float
    base_speed_kmh: float
    slope_deg: float | None
    elevation_m: float | None
    terrain_coverage: float


def validate_srtm(dataset: DatasetReader, x: int, y: int) -> None:
    transform = dataset.transform
    bounds = dataset.bounds
    tolerance = 0.03 * ARCSECOND
    if (dataset.count != 1 or dataset.crs is None or dataset.crs.to_epsg() != 4326
            or transform.b != 0 or transform.d != 0
            or not math.isclose(transform.a, ARCSECOND, rel_tol=0, abs_tol=tolerance)
            or not math.isclose(transform.e, -ARCSECOND, rel_tol=0, abs_tol=tolerance)
            or bounds.left > x - 2 * ARCSECOND or bounds.bottom > y - 2 * ARCSECOND
            or bounds.right < x + 1 + 2 * ARCSECOND
            or bounds.top < y + 1 + 2 * ARCSECOND):
        raise ValueError(f"DEM tile {x},{y} is not a buffered WGS84 one-arc-second raster")


def retrieve_raster(x: int, y: int) -> Path:
    path = DATA / "srtm" / f"e{x}_n{y}.tif"
    if path.is_file():
        try:
            with rasterio.open(path) as cached:
                validate_srtm(cached, x, y)
            return path
        except (OSError, ValueError, rasterio.errors.RasterioError):
            LOG.warning("Cached DEM tile %s,%s failed validation; will replace it", x, y)
    key = os.getenv("OPENTOPOGRAPHY_API_KEY")
    if not key:
        raise RuntimeError("Set OPENTOPOGRAPHY_API_KEY before downloading NASA SRTMGL1 tiles")
    with atomic_data_file(path) as temporary:
        try:
            with httpx.Client(timeout=180) as http:
                with http.stream("GET", DEM_API, params={
                    "demtype": "SRTMGL1", "south": y - TILE_PAD, "north": y + 1 + TILE_PAD,
                    "west": x - TILE_PAD, "east": x + 1 + TILE_PAD,
                    "outputFormat": "GTiff", "API_Key": key,
                }) as response:
                    if response.status_code != 200:
                        raise RuntimeError(f"SRTM tile {x},{y} returned HTTP {response.status_code}")
                    with temporary.open("wb") as output:
                        for chunk in response.iter_bytes():
                            output.write(chunk)
        except httpx.HTTPError:
            raise RuntimeError(f"SRTM tile {x},{y} download failed") from None
        with rasterio.open(temporary) as dataset:
            validate_srtm(dataset, x, y)
    return path


@lru_cache(maxsize=3)
def terrain_tile(x: int, y: int) -> tuple[np.ndarray, np.ndarray, Affine]:
    with rasterio.open(retrieve_raster(x, y)) as dem:
        elevation = dem.read(1, masked=True).astype("float32").filled(np.nan)
        transform = dem.transform
    longitude = transform.c
    latitudes = transform.f + (np.arange(elevation.shape[0]) + 0.5) * transform.e
    lons = np.full_like(latitudes, longitude)
    _, _, dx = GEOD.inv(lons, latitudes, lons + transform.a, latitudes)
    _, _, dy = GEOD.inv(lons, latitudes, lons, latitudes + transform.e)
    dzdy, dzdx = np.gradient(elevation)
    slope = np.degrees(np.arctan(np.hypot(dzdx / dx[:, None], dzdy / dy[:, None]))).astype("float32")
    return elevation, slope, ~transform


def terrain_profile(line: LineString, length: float) -> tuple[list[tuple[int, int]], list[tuple[float, float]]]:
    samples = [line.interpolate(float(value), normalized=True).coords[0]
               for value in np.linspace(0, 1, math.ceil(length / 30) + 1)]
    return [(math.floor(lon), math.floor(lat)) for lon, lat in samples], samples


def road_records(districts: list[tuple[str, str, bytes]]) -> list[RoadRecord]:
    ox.settings.use_cache = True
    ox.settings.cache_folder = DATA / "osm-cache"
    ox.settings.requests_timeout = 300
    ox.settings.overpass_url = os.getenv('OSMNX_OVERPASS_URL', ox.settings.overpass_url)
    footprint = union_all([from_wkb(blob).buffer(0) for _, _, blob in districts]).intersection(box(*BOUNDS)).buffer(0)
    if footprint.is_empty:
        raise ValueError("No polygonal OSM import footprint")
    graph = ox.graph_from_polygon(footprint, network_type="drive", custom_filter=ROAD_FILTER,
                                  simplify=False, retain_all=True)
    graph = ox.routing.add_edge_speeds(graph, hwy_speeds={
        "motorway": 85, "trunk": 65, "primary": 55, "secondary": 45, "tertiary": 35,
        "motorway_link": 45, "trunk_link": 35, "primary_link": 30,
        "secondary_link": 25, "tertiary_link": 20,
    }, fallback=35)
    output: list[RoadRecord] = []
    expected_samples: list[int] = []
    tile_samples: dict[tuple[int, int], list[tuple[int, float, float]]] = defaultdict(list)
    elevations: list[list[float]] = []
    slopes: list[list[float]] = []
    for u, v, key, edge in graph.edges(keys=True, data=True):
        start, finish = ((graph.nodes[node]["x"], graph.nodes[node]["y"]) for node in (u, v))
        line = edge.get("geometry") or LineString((start, finish))
        if line.coords[0][:2] != start and line.coords[-1][:2] == start:
            line = LineString(list(line.coords)[::-1])
        if line.coords[0][:2] != start or line.coords[-1][:2] != finish:
            raise ValueError(f"OSM edge geometry disagrees with node IDs {(u, v, key)}")
        length = max(GEOD.geometry_length(line), GEOD.inv(*start, *finish)[2])
        if length <= 0:
            continue
        values = edge["osmid"]
        osm_ids = sorted(set(values if isinstance(values, list) else [values]))
        coords = tuple(line.coords)
        canonical = min(coords, coords[::-1])
        physical_key = hashlib.sha256(
            repr((tuple(osm_ids), min(u, v), max(u, v), canonical)).encode("utf-8")
        ).hexdigest()
        def tag(name: str) -> str | None:
            value = edge.get(name)
            return "; ".join(map(str, value)) if isinstance(value, list) else value
        row_index = len(output)
        highway_type = tag("highway")
        if not highway_type:
            raise ValueError(f"OSM edge {(u, v, key)} lacks a highway tag")
        output.append(RoadRecord(
            u, v, key, osm_ids, physical_key, tag("name"), highway_type, tag("ref"),
            line.wkb, float(length), float(max(5.0, min(130.0, edge["speed_kph"]))),
            None, None, 0.0,
        ))
        elevations.append([])
        slopes.append([])
        tiles, samples = terrain_profile(line, length)
        expected_samples.append(len(samples))
        for tile, (lon, lat) in zip(tiles, samples, strict=True):
            tile_samples[tile].append((row_index, lon, lat))
    if not output:
        raise RuntimeError("OSM returned no usable road segments")
    for (x, y), points in sorted(tile_samples.items()):
        elevation, slope, inverse = terrain_tile(x, y)
        for index, lon, lat in points:
            col, row = inverse * (lon, lat)
            r, c = math.floor(row), math.floor(col)
            if 0 <= r < slope.shape[0] and 0 <= c < slope.shape[1]:
                if np.isfinite(slope[r, c]) and np.isfinite(elevation[r, c]):
                    elevations[index].append(float(elevation[r, c]))
                    slopes[index].append(float(slope[r, c]))
    for index, (heights, gradients, expected) in enumerate(
        zip(elevations, slopes, expected_samples, strict=True)
    ):
        coverage = len(gradients) / expected
        output[index] = output[index]._replace(
            slope_deg=float(np.percentile(gradients, 90)) if coverage >= MIN_TERRAIN_COVERAGE else None,
            elevation_m=float(np.median(heights)) if heights else None,
            terrain_coverage=coverage,
        )
    unscored = sum(row.slope_deg is None for row in output)
    if unscored:
        LOG.warning("%d/%d edges have insufficient DEM coverage for hazard scoring", unscored, len(output))
    return output


def parse_districts(payload: object) -> list[tuple[str, str, bytes]]:
    if (not isinstance(payload, dict) or payload.get("type") != "FeatureCollection"
            or not isinstance(payload.get("features"), list)):
        raise ValueError("District download must be a GeoJSON FeatureCollection")
    bounds = box(*BOUNDS)
    output: list[tuple[str, str, bytes]] = []
    used_ids: set[str] = set()
    for feature in payload["features"]:
        properties = feature["properties"]
        identifier, name = properties["shapeID"], properties["shapeName"]
        if not isinstance(identifier, str) or not identifier or not isinstance(name, str) or not name:
            raise ValueError("Invalid district identifiers")
        if identifier in used_ids:
            raise ValueError(f"Duplicate district identifier {identifier}")
        used_ids.add(identifier)
        geom = shape(feature["geometry"])
        if geom.geom_type not in {"Polygon", "MultiPolygon"} or geom.is_empty:
            raise ValueError(f"Invalid polygonal geometry for district {identifier}")
        if geom.intersects(bounds):
            multi = geom if isinstance(geom, MultiPolygon) else MultiPolygon([geom])
            output.append((identifier, name, multi.wkb))
    if not output:
        raise ValueError("No district boundaries intersect the road import area")
    return output


def district_records() -> list[tuple[str, str, bytes]]:
    target = DATA / "india-adm2.geojson"
    if target.exists():
        try:
            return parse_districts(json.loads(target.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            LOG.warning("Invalid cached district data; will replace it")
    with httpx.Client(timeout=120, follow_redirects=True) as http:
        response = http.get(DISTRICT_API)
        response.raise_for_status()
        boundary = http.get(response.json()["gjDownloadURL"])
        boundary.raise_for_status()
        payload = boundary.json()
    records = parse_districts(payload)
    with atomic_data_file(target) as temporary:
        temporary.write_text(json.dumps(payload), encoding="utf-8")
    return records


async def ingest(roads: list[RoadRecord], districts: list[tuple[str, str, bytes]], weather: bool) -> None:
    conn = await asyncpg.connect(database_url())
    try:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1::bigint)", GEOGRAPHY_LOCK)
            await conn.executemany("""
                INSERT INTO districts VALUES($1,$2,ST_Multi(ST_CollectionExtract(
                    ST_MakeValid(ST_GeomFromWKB($3,4326)),3)))
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,geom=excluded.geom
            """, districts)
            await conn.execute("""
                CREATE TEMP TABLE ingest_stage(
                    source bigint,target bigint,edge_key integer,osm_id bigint[],
                    physical_key text,name text,highway_type text,highway_ref text,wkb bytea,
                    length_m float8,base_speed_kmh real,slope_deg real,elevation_m real,terrain_coverage real,
                    PRIMARY KEY(source,target,edge_key)
                ) ON COMMIT DROP
            """)
            await conn.copy_records_to_table("ingest_stage", records=roads)
            await conn.execute("CREATE INDEX ON ingest_stage(physical_key)")
            await conn.execute("""
                INSERT INTO orphaned_road_closures(physical_key,geom)
                SELECT DISTINCT ON (r.physical_key) r.physical_key,r.geom
                FROM road_segments r WHERE r.is_blocked AND NOT EXISTS (
                    SELECT 1 FROM ingest_stage i WHERE i.physical_key=r.physical_key
                ) ORDER BY r.physical_key,r.id
                ON CONFLICT(physical_key) DO UPDATE SET geom=excluded.geom,
                    detected_at=transaction_timestamp(),reconciled_at=NULL
                WHERE orphaned_road_closures.reconciled_at IS NOT NULL
            """)
            await conn.execute("""
                CREATE TEMP TABLE ingest_direct_closures ON COMMIT DROP AS
                SELECT DISTINCT physical_key FROM road_segments WHERE is_blocked
            """)
            await conn.execute("CREATE UNIQUE INDEX ON ingest_direct_closures(physical_key)")
            await conn.execute("""
                INSERT INTO road_segments(source,target,edge_key,osm_id,physical_key,name,highway_type,
                    highway_ref,geom,length_m,base_speed_kmh,slope_deg,elevation_m,terrain_coverage,district_id,is_blocked)
                SELECT s.source,s.target,s.edge_key,s.osm_id,s.physical_key,s.name,s.highway_type,
                    s.highway_ref,g.geom,s.length_m,s.base_speed_kmh,s.slope_deg,s.elevation_m,s.terrain_coverage,d.id,
                    c.physical_key IS NOT NULL
                FROM ingest_stage s
                LEFT JOIN ingest_direct_closures c USING(physical_key)
                CROSS JOIN LATERAL (SELECT ST_GeomFromWKB(s.wkb,4326) AS geom) g
                LEFT JOIN LATERAL (
                    SELECT id FROM districts
                    WHERE id=ANY($1::text[]) AND ST_Covers(geom,ST_LineInterpolatePoint(g.geom,0.5))
                    ORDER BY id LIMIT 1
                ) d ON true
                ON CONFLICT(source,target,edge_key) DO UPDATE SET
                  osm_id=excluded.osm_id,physical_key=excluded.physical_key,name=excluded.name,
                  highway_type=excluded.highway_type,highway_ref=excluded.highway_ref,
                  geom=excluded.geom,length_m=excluded.length_m,base_speed_kmh=excluded.base_speed_kmh,
                  slope_deg=excluded.slope_deg,elevation_m=excluded.elevation_m,
                  terrain_coverage=excluded.terrain_coverage,district_id=excluded.district_id,
                  rainfall_mm_24h=NULL,forecast_mm_24h=NULL,soil_saturation_index=NULL,risk_score=NULL,weather_at=NULL,
                  weather_requested_at=NULL,hazard_model_sha256=NULL,is_blocked=excluded.is_blocked
            """, [district[0] for district in districts])
            await conn.execute("""
                DELETE FROM road_segments r WHERE NOT EXISTS (
                    SELECT 1 FROM ingest_stage s WHERE (s.source,s.target,s.edge_key)=(r.source,r.target,r.edge_key)
                )
            """)
            await conn.execute("""
                UPDATE incidents i SET physical_key=NULL,needs_road_review=true
                WHERE NOT i.resolved AND i.physical_key IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM road_segments r WHERE r.physical_key=i.physical_key
                )
            """)
            await conn.execute("UPDATE geography_generation SET value=value+1 WHERE singleton")
        print(f"Imported {len(roads):,} directed edges and {len(districts)} districts")
        for row in await conn.fetch("""
            SELECT highway_ref,count(*) AS directed_edges FROM road_segments
            WHERE highway_ref ~* $1 GROUP BY highway_ref ORDER BY highway_ref
        """, CORRIDOR_REF):
            print(dict(row))
        if weather:
            model, digest = load_model_with_digest()
            print(f"Updated weather for {await refresh(conn, model, digest):,} edges")
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Import real OSM, NASA SRTMGL1 and geoBoundaries data")
    parser.add_argument("--geography-only", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    districts = district_records()
    asyncio.run(ingest(road_records(districts), districts, not args.geography_only))


if __name__ == "__main__":
    main()
