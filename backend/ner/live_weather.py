"""Live route forecasts, with provider attribution and local, non-authoritative cache."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
from threading import BoundedSemaphore, Lock
from time import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PRIMARY = "open-meteo"
SECONDARY = "met-norway"
MAX_STALE = 24 * 3600
MET_URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
MET_SLOTS = BoundedSemaphore(3)
MET_LOCK = Lock()
MET_RETRY_AT = 0.


def utc(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("No UTC offset")
    return dt.timestamp()


def http_date(value):
    try:
        dt = parsedate_to_datetime(value)
        return dt.timestamp() if dt.tzinfo else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def default_cache():
    if configured := os.environ.get("ROUTESHIELD_WEATHER_CACHE"):
        return Path(configured)
    base = os.environ.get("LOCALAPPDATA" if os.name == "nt" else "XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / "RouteShield" / "forecast-v1.sqlite3"


class ForecastCache:
    """Best-effort, bounded SQLite cache shared by the local app across restarts."""
    def __init__(self, path=None):
        self.path = path

    def _open(self):
        path = self.path if self.path is not None else default_cache()
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, timeout=.5)
        db.execute("CREATE TABLE IF NOT EXISTS forecast (key TEXT PRIMARY KEY, retrieved REAL, data TEXT)")
        return db

    def read(self, key, now):
        from contextlib import closing
        try:
            with closing(self._open()) as db:
                row = db.execute("SELECT data FROM forecast WHERE key=? AND retrieved BETWEEN ? AND ?",
                                 (self._key(key), now - MAX_STALE, now)).fetchone()
            return json.loads(row[0]) if row else None
        except (OSError, sqlite3.Error, ValueError):
            return None

    def write(self, key, data, now):
        from contextlib import closing
        try:
            encoded = json.dumps(data, allow_nan=False, separators=(",", ":"))
            if len(encoded) > 2_000_000:
                return
            with closing(self._open()) as db, db:
                db.execute("INSERT INTO forecast VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
                           "retrieved=excluded.retrieved, data=excluded.data WHERE excluded.retrieved>=forecast.retrieved",
                           (self._key(key), data["retrieved"], encoded))
                db.execute("DELETE FROM forecast WHERE retrieved<?", (now - MAX_STALE,))
                db.execute("DELETE FROM forecast WHERE key IN (SELECT key FROM forecast ORDER BY retrieved DESC LIMIT -1 OFFSET 256)")
        except (OSError, sqlite3.Error, ValueError):
            pass

    @staticmethod
    def _key(key):
        return hashlib.sha256(key.encode()).hexdigest()


def record(provider, data, retrieved, expires, issued=None, last_modified=None):
    return dict(provider=provider, data=data, retrieved=retrieved, expires=expires,
                issued=issued, last_modified=last_modified)


def source(record, freshness):
    summary = dict(provider=record["provider"], retrievedAt=utc(record["retrieved"]),
                   expiresAt=utc(record["expires"]), freshness=freshness)
    if record.get("dataset"):
        summary["dataset"] = record["dataset"]
    if record.get("issued") is not None:
        summary["issuedAt"] = utc(record["issued"])
    return summary


def _met_intervals(payload):
    props = payload["properties"]
    units = props["meta"]["units"]
    if units.get("precipitation_amount") != "mm":
        raise ValueError("Unsupported MET Norway precipitation units")
    issued = timestamp(props["meta"]["updated_at"])
    intervals = []
    for row in props["timeseries"]:
        vals = row["data"]
        rain = vals.get("next_1_hours", {}).get("details", {}).get("precipitation_amount")
        if not number(rain):
            continue
        start = timestamp(row["time"])
        gust = vals.get("instant", {}).get("details", {}).get("wind_speed_of_gust")
        # Gust is instantaneous in this product; never silently substitute mean wind.
        gust = gust * 3.6 if units.get("wind_speed_of_gust") == "m/s" and number(gust) else None
        intervals.append([start, rain, gust])
    return issued, intervals


def _met_get(url, agent, prior, now):
    global MET_RETRY_AT
    request = Request(url, headers={"User-Agent": agent, "Accept": "application/json"})
    if prior and prior.get("last_modified"):
        request.add_header("If-Modified-Since", prior["last_modified"])
    with MET_SLOTS:
        with MET_LOCK:
            if now < MET_RETRY_AT:
                return None
        try:
            with urlopen(request, timeout=3) as reply:
                expires = http_date(reply.headers.get("Expires"))
                raw = reply.read(1_000_001)
                if len(raw) > 1_000_000:
                    return None
                issued, data = _met_intervals(json.loads(raw))
                last_modified = reply.headers.get("Last-Modified")
        except HTTPError as exc:
            if exc.code in (403, 429, 503):
                retry = exc.headers.get("Retry-After", "")
                until = now + min(3600, int(retry)) if retry.isdigit() else (http_date(retry) or now + 300)
                with MET_LOCK:
                    MET_RETRY_AT = max(MET_RETRY_AT, min(until, now + 3600), now + 60)
            if exc.code != 304 or not prior:
                return None
            expires = http_date(exc.headers.get("Expires"))
            issued, data = prior["issued"], prior["data"]
            last_modified = exc.headers.get("Last-Modified") or prior.get("last_modified")
        except (OSError, KeyError, TypeError, ValueError, OverflowError):
            return None
    if not number(issued) or issued > now + 300 or not data:
        return None
    # Serve cache through provider expiry before recontacting, but never tell a user
    # an expired response or >12-hour-old issue is a current forecast.
    return dict(record(SECONDARY, data, now, min(expires or now, issued + 43200), issued, last_modified),
                provider_expires=expires or now + 300)


def primary_forecast(url, read, now, cache, *, dataset="best-match"):
    # The existing client caches within 15-minute buckets. Use the bucket start as
    # a conservative retrieval time instead of silently extending first-fetch age.
    cached = cache.read(url, now)
    if cached and now < cached["expires"]:
        return cached, None
    try:
        data = read(url)
    except ValueError:
        return cached, "invalid_response"
    except OSError:
        return cached, "network_error"
    except Exception as exc:
        # ProviderError belongs to wide_map, which already imports the corridor.
        if not hasattr(exc, "code"):
            raise
        return cached, exc.code
    if not isinstance(data, list) or len(data) != 5 or not any(
            isinstance(site, dict) and isinstance(site.get("hourly"), dict) for site in data):
        return cached, "invalid_response"
    # Match the upstream memory-cache bucket, including rollovers.
    retrieved = now // 900 * 900
    result = record(PRIMARY, data, retrieved, retrieved + 900)
    result["dataset"] = dataset
    return result, None


def met_forecasts(points, now, cache, *, offline=False):
    # Opt in with a truthful application identity/contact; never invent a contact.
    agent = os.environ.get("ROUTESHIELD_MET_USER_AGENT", "").strip()

    def lookup(point):
        lon, lat = point
        url = MET_URL + "?" + urlencode({"lat": f"{lat:.3f}", "lon": f"{lon:.3f}"})
        prior = cache.read(url, now)
        if offline or not agent or (prior and now < prior.get("provider_expires", prior["expires"])):
            return prior
        result = _met_get(url, agent, prior, now)
        if result:
            cache.write(url, result, now)
        return result or prior

    if not points:
        return []
    with ThreadPoolExecutor(max_workers=min(3, len(points))) as pool:
        return list(pool.map(lookup, points))


def met_at_passage(items, passage):
    for start, rain, gust in items:
        if start <= passage < start + 3600:
            return dict(rain=rain, snow=None, gust=gust, factor=.30 if rain >= 7.5 else .15 if rain >= 2.5 else 0,
                        passageAt=utc(passage), validAt=utc(start+3600))
    return None


class NoCache:
    """Explicit no-persistence option for tests and retrospective callers."""
    def read(self, key, now):
        return None

    def write(self, key, data, now):
        pass
