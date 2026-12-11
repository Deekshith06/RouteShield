"""Bootstrap the local PostGIS console from the bundled, dated OSM graph."""
import argparse
import asyncio
import gzip
import json
import math
import sqlite3
from contextlib import closing
from hashlib import sha256
from itertools import islice
from pathlib import Path

import asyncpg
from pyproj import Geod

from .config import BOUNDS, GEOGRAPHY_LOCK, database_url
from .regional_routes import COORD, DATABASE

ROAD_CLASSES = tuple(c + suffix for c in ('motorway', 'trunk', 'primary', 'secondary', 'tertiary')
                     for suffix in ('', '_link'))
GEOD = Geod(ellps='WGS84')
DISTRICTS = Path(__file__).parent / 'observations' / 'india_study_districts.geojson.gz'
DISTRICT_SOURCE = DISTRICTS.with_name('india_study_districts.source.json')
COLS = ('way_id', 'source', 'target', 'edge_key', 'physical_key', 'name', 'highway_type',
        'highway_ref', 'wkt', 'length_m', 'base_speed_kmh')
CREATE_STAGE = """CREATE TEMP TABLE local_road_stage (
    way_id bigint, source bigint, target bigint, edge_key integer, physical_key text,
    name text, highway_type text, highway_ref text, wkt text, length_m float8, base_speed_kmh real
) ON COMMIT DROP"""
INSERT_ROADS = """INSERT INTO road_segments
    (osm_id,source,target,edge_key,physical_key,name,highway_type,highway_ref,geom,length_m,base_speed_kmh,district_id)
    SELECT ARRAY[r.way_id],r.source,r.target,r.edge_key,r.physical_key,r.name,r.highway_type,r.highway_ref,
           g.geom,r.length_m,r.base_speed_kmh,d.id
    FROM local_road_stage r CROSS JOIN LATERAL (SELECT ST_GeomFromText(r.wkt,4326) AS geom) g
    LEFT JOIN LATERAL (SELECT id FROM districts d0 WHERE ST_Covers(d0.geom,ST_LineInterpolatePoint(g.geom,0.5))
                       ORDER BY id LIMIT 1) d ON true"""


def district_records():
    raw = DISTRICTS.read_bytes()
    source = json.loads(DISTRICT_SOURCE.read_text(encoding='utf-8'))
    if sha256(raw).hexdigest() != source['fileSha256']:
        raise ValueError('The bundled district file does not match its source manifest.')
    features = json.loads(gzip.decompress(raw))['features']
    if len(features) != source['districts']:
        raise ValueError('The bundled district count does not match its source manifest.')
    return [(f['properties']['shapeID'],f['properties']['shapeName'],json.dumps(f['geometry'])) for f in features]


def records(bounds=BOUNDS):
    limits = tuple(round(n * 1_000_000) for n in bounds)
    with closing(sqlite3.connect(DATABASE.as_uri() + '?mode=ro', uri=True)) as db:
        classes = ','.join('?' * len(ROAD_CLASSES))
        query = f"""SELECT e.id,e.a,e.b,e.way,e.metres,e.seconds,e.f,e.r,e.shape,w.label,w.roadclass,
                            a.x,a.y,b.x,b.y
                     FROM edge e JOIN way w ON w.id=e.way
                     JOIN node a ON a.id=e.a JOIN node b ON b.id=e.b
                     WHERE w.roadclass IN ({classes}) AND
                     ((a.x BETWEEN ? AND ? AND a.y BETWEEN ? AND ?)
                      OR (b.x BETWEEN ? AND ? AND b.y BETWEEN ? AND ?)) ORDER BY e.id"""
        west, south, east, north = limits
        limits = (west, east, south, north)
        for key, start, end, way, length, seconds, fwd, rev, blob, label, kind, ax, ay, bx, by in db.execute(query, (*ROAD_CLASSES, *limits, *limits)):
            shape = list(COORD.iter_unpack(blob))
            if len(shape) < 2 or shape[0] != (ax, ay) or shape[-1] != (bx, by):
                raise ValueError(f'OSM graph shape does not match endpoints for edge {key}')
            points = [(x / 1e6, y / 1e6) for x, y in shape]
            measure = GEOD.line_length(*zip(*points))
            if not math.isfinite(measure) or measure <= 0 or not seconds > 0:
                raise ValueError(f'OSM graph length or time is invalid for edge {key}')
            speed = min(60., max(1., length / seconds * 3.6))
            reference = label if label and label.startswith(('NH', 'SH', 'AH')) else None
            physical = f'local-osm:{way}:{key}'
            for u, v, coords in ((start, end, points if fwd else None), (end, start, points[::-1] if rev else None)):
                if coords is None or u == v:
                    continue
                wkt = 'LINESTRING(' + ','.join(f'{x:.6f} {y:.6f}' for x, y in coords) + ')'
                yield (way, u, v, key, physical, label or None, kind, reference, wkt, measure + 0.001, speed)


async def seed(conn, *, limit=None, test_inserts=False):
    async with conn.transaction():
        await conn.execute('SELECT pg_advisory_xact_lock($1::bigint)', GEOGRAPHY_LOCK)
        if await conn.fetchval('SELECT EXISTS(SELECT FROM road_segments)'):
            return 0
        await conn.executemany("""INSERT INTO districts (id,name,geom)
             VALUES ($1,$2,ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON($3),4326)),3)))
             ON CONFLICT (id) DO NOTHING""",district_records())
        await conn.execute(CREATE_STAGE)
        rows = islice(records(), limit)
        if test_inserts:
            await conn.executemany('INSERT INTO local_road_stage VALUES (' + ','.join(f'${i}' for i in range(1,len(COLS)+1)) + ')',rows)
        else:
            await conn.copy_records_to_table('local_road_stage', records=rows, columns=COLS)
        count = await conn.fetchval('SELECT count(*) FROM local_road_stage')
        if not count:
            raise RuntimeError('No real road data was selected; the database was not changed.')
        await conn.execute(INSERT_ROADS)
        await conn.execute('UPDATE geography_generation SET value=value+1 WHERE singleton')
        return count


async def run():
    conn = await asyncpg.connect(database_url(), command_timeout=600)
    try:
        count = await seed(conn)
        print(f'Added {count:,} directed roads from the bundled OSM snapshot.' if count else
              'Roads already exist. Left the imported network and field reports unchanged.')
    finally:
        await conn.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    asyncio.run(run())
