import argparse
import asyncio
import hashlib
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import asyncpg
import httpx
import json
import numpy as np
from numpy.typing import NDArray
from .landslide import CARD, bucket, train as fit_observed

from .config import GEOGRAPHY_LOCK, MIN_TERRAIN_COVERAGE, MODEL_PATH, database_url
from .data_files import atomic_data_file

WEATHER = "https://api.open-meteo.com/v1/forecast"
LOG = logging.getLogger(__name__)
GRID_DEGREES = 0.25


def train() -> None:
    card = fit_observed()
    with atomic_data_file(MODEL_PATH) as temp:
        temp.write_text(json.dumps(card,indent=2)+"\n",encoding="utf8")
    print(card["metrics"])


def load_model_with_digest() -> tuple[dict, str]:
    data = (MODEL_PATH if MODEL_PATH.exists() else CARD).read_bytes()
    model = json.loads(data)
    if model.get("version") != 1 or len(model["ranks"]) != 25:
        raise ValueError("Expected a catalog-trained landslide exposure model.")
    return model, hashlib.sha256(data).hexdigest()


def load_model() -> dict:
    return load_model_with_digest()[0]


def score(model, saturation, rainfall):
    result=np.full(len(rainfall), np.nan)
    for i,(soil,recent) in enumerate(zip(saturation,rainfall,strict=True)):
        if np.isfinite(recent) and recent>=0 and 0<=soil<1:
            older=-85*np.log1p(-soil)
            result[i]=model["ranks"][bucket(model,recent,older)]
    return result


def batches(values: list[tuple[float, float]], size: int) -> Iterator[list[tuple[float, float]]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


def provider_time(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    return timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp.astimezone(UTC)


def parse_weather(payload: object, anchor: datetime) -> tuple[float, float, float]:
    if not isinstance(payload, dict) or not isinstance(payload.get("hourly"), dict):
        raise ValueError("Missing hourly observations")
    hourly = payload["hourly"]
    raw_times, raw_precipitation = hourly.get("time"), hourly.get("precipitation")
    if not isinstance(raw_times, list) or not isinstance(raw_precipitation, list):
        raise ValueError("Missing precipitation arrays")
    if len(raw_times) != len(raw_precipitation) or not all(isinstance(item, str) for item in raw_times):
        raise ValueError("Invalid precipitation arrays")

    times = [provider_time(value) for value in raw_times]
    # Open-Meteo precipitation is accumulated over the hour ending at each timestamp.
    cutoff = times.index(anchor) + 1
    if cutoff < 72 or cutoff + 24 > len(times):
        raise ValueError("Weather requires 72 completed hours and 24 following hours")
    first, last = cutoff - 72, cutoff + 24
    window_times = times[first:last]
    if any(later - earlier != timedelta(hours=1) for earlier, later in zip(window_times, window_times[1:])):
        raise ValueError("Non-contiguous hourly precipitation")
    raw_window = raw_precipitation[first:last]
    if not all(type(value) in (int, float) for value in raw_window):
        raise ValueError("Missing or nonnumeric precipitation")
    precipitation = np.asarray(raw_window, dtype=float)
    if not np.isfinite(precipitation).all() or (precipitation < 0).any():
        raise ValueError("Nonfinite or negative precipitation")
    past, future = precipitation[:72], precipitation[72:]
    antecedent = float(past[:48].sum())
    saturation = float(-np.expm1(-antecedent / 85))
    return float(past[-24:].sum()), float(future.sum()), saturation


async def grid_weather(points: list[tuple[float, float]], anchor: datetime
                       ) -> dict[tuple[float, float], tuple[float, float, float]]:
    output: dict[tuple[float, float], tuple[float, float, float]] = {}
    async with httpx.AsyncClient(timeout=45) as http:
        for group in batches(points, 25):
            try:
                response = await http.get(WEATHER, params={
                    "latitude": ",".join(str(lat) for _, lat in group),
                    "longitude": ",".join(str(lon) for lon, _ in group),
                    "hourly": "precipitation", "past_days": 4, "forecast_days": 2,
                    "timezone": "GMT", "timeformat": "iso8601",
                })
                response.raise_for_status()
                payload = response.json()
                records = payload if isinstance(payload, list) else [payload]
                if len(records) != len(group):
                    raise ValueError("Unexpected weather response count")
            except (httpx.HTTPError, ValueError):
                LOG.warning("Skipping failed weather request for %d cells", len(group), exc_info=True)
                continue
            for point, record in zip(group, records, strict=True):
                try:
                    output[point] = parse_weather(record, anchor)
                except (ValueError, TypeError, OverflowError):
                    LOG.warning("Skipping invalid Open-Meteo cell %s", point)
    return output


async def refresh(conn: asyncpg.Connection, model: dict, digest: str) -> int:
    requested_at = datetime.now(UTC)
    anchor = requested_at.replace(minute=0, second=0, microsecond=0)
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        generation = await conn.fetchval("SELECT value FROM geography_generation WHERE singleton")
        if generation is None:
            raise RuntimeError("Missing geography generation; apply the database migration")
        rows = await conn.fetch("""
            SELECT id, CASE WHEN terrain_coverage >= $2::real THEN slope_deg END AS slope_deg,
              round(ST_X(p)/$1::float8)*$1 AS lon,round(ST_Y(p)/$1::float8)*$1 AS lat
            FROM road_segments CROSS JOIN LATERAL
              (SELECT ST_LineInterpolatePoint(geom,0.5) AS p) midpoint
            ORDER BY id
        """, GRID_DEGREES, MIN_TERRAIN_COVERAGE)
    if not rows:
        raise RuntimeError("Import the road network before refreshing weather")

    points = sorted({(row["lon"], row["lat"]) for row in rows})
    weather = await grid_weather(points, anchor)
    LOG.info("Weather refresh received %d/%d query cells", len(weather), len(points))
    selected = [row for row in rows if (row["lon"], row["lat"]) in weather]
    if not selected:
        raise RuntimeError("No usable weather cells; existing edge observations were retained")
    conditions = np.asarray([weather[row["lon"], row["lat"]] for row in selected], dtype=float)
    scores = await asyncio.to_thread(
        score, model, conditions[:, 2], conditions[:, 0],
    )
    records = [
        (row["id"], float(observed), float(forecast), float(soil),
         float(risk) if np.isfinite(risk) and [row["lat"],row["lon"]] in model["sites"] else None, anchor, requested_at, digest)
        for row, (observed, forecast, soil), risk in zip(selected, conditions, scores, strict=True)
    ]
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock_shared($1::bigint)", GEOGRAPHY_LOCK)
        current = await conn.fetchval("SELECT value FROM geography_generation WHERE singleton")
        if current != generation:
            raise RuntimeError("Geography changed during scoring; retry weather refresh")
        await conn.execute("""CREATE TEMP TABLE weather_stage(
            id bigint PRIMARY KEY, rainfall real, forecast real, saturation real, risk double precision,
            issued timestamptz, requested_at timestamptz, model_sha256 text
        ) ON COMMIT DROP""")
        await conn.copy_records_to_table("weather_stage", records=records)
        result = await conn.execute("""
            UPDATE road_segments r SET rainfall_mm_24h=w.rainfall,forecast_mm_24h=w.forecast,
              soil_saturation_index=w.saturation,risk_score=w.risk,weather_at=w.issued,
              weather_requested_at=w.requested_at,hazard_model_sha256=w.model_sha256
            FROM weather_stage w WHERE r.id=w.id
              AND (r.weather_requested_at IS NULL OR r.weather_requested_at < w.requested_at)
        """)
    return int(result.rsplit(" ", 1)[-1])


async def run_weather(interval: int | None) -> None:
    while True:
        try:
            model, digest = await asyncio.to_thread(load_model_with_digest)
            conn = await asyncpg.connect(database_url(), timeout=15)
            try:
                LOG.info("Updated %s edges", await refresh(conn, model, digest))
            finally:
                await conn.close()
        except (asyncpg.PostgresError, OSError, TimeoutError, ValueError, RuntimeError):
            if interval is None:
                raise
            LOG.exception("Weather refresh failed. Existing observations retain their timestamps.")
        if interval is None:
            return
        await asyncio.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and refresh the NER hazard scoring model")
    parser.add_argument("command", choices=("train", "refresh", "serve"))
    parser.add_argument("--interval", type=int, default=1800)
    args = parser.parse_args()
    if args.interval < 300:
        parser.error("--interval must be at least 300 seconds")
    logging.basicConfig(level=logging.INFO)
    if args.command == "train":
        train()
    else:
        asyncio.run(run_weather(args.interval if args.command == "serve" else None))


if __name__ == "__main__":
    main()
