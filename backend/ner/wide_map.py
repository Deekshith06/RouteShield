"""User-triggered place and road lookups for the country-wide planning view."""
from contextlib import closing
from functools import lru_cache
import json
import math
from datetime import datetime, timezone
from .corridor import conditions, freight_minutes
from .road_checks import mapped_restriction_ways, RegionalAccessHistory
from .regional_routes import regional_directions
from .journey import number, trip
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import os
from pathlib import Path
import sqlite3
from threading import Lock
from time import monotonic,sleep,time
import unicodedata
from urllib.error import URLError,HTTPError
from urllib.parse import urlencode
from urllib.request import Request,urlopen

INDEX=Path(__file__).with_name("india_places.sqlite")
PHOTON=os.environ.get("ROUTESHIELD_GEOCODER","https://photon.komoot.io/api/")
OSRM=os.environ.get("ROUTESHIELD_ROUTER","https://routing.openstreetmap.de/routed-car/route/v1/driving")


class ProviderError(Exception):
    def __init__(self, message="Live provider unavailable", *, code="provider_error"):
        super().__init__(message)
        self.code = code


class Service:
    offline_demo = False

    def __init__(self, timeout=12):
        self.timeout=timeout
        self.lock=Lock()
        self.last=0.
        self.failures=0
        self.retry_after=0.

    def backoff(self):
        self.failures=min(5,self.failures+1)
        self.retry_after=monotonic()+15*2**(self.failures-1)

    @lru_cache(maxsize=128)
    def read(self,url, cache_period=None):
        with self.lock:
            if monotonic()<self.retry_after:
                raise ProviderError("Map provider temporarily unavailable. Please retry shortly.", code="backoff")
            sleep(max(0,self.last+1.05-monotonic()))
            self.last=monotonic()
            try:
                request=Request(url,headers={"User-Agent":"RouteShield-NER/2.1 (academic delivery planner)","Accept":"application/json"})
                with urlopen(request,timeout=self.timeout) as r:
                    raw=r.read(16_000_001)
                if len(raw)>16_000_000:
                    raise ProviderError("Route response too large. Try a shorter trip.", code="invalid_response")
                data=json.loads(raw)
                self.failures=0
                return data
            except HTTPError as exc:
                if exc.code==429 or exc.code>=500:
                    self.backoff()
                if exc.code==400:
                    try:
                        code=json.loads(exc.read(4096)).get("code")
                    except ValueError:
                        code=None
                    if code in ("NoSegment","NoRoute"):
                        raise ValueError("No connected road near one of these points. Move the pin onto a road.") from None
                raise ProviderError("Map provider unavailable. Please retry shortly.",
                                    code="rate_limited" if exc.code==429 else "provider_error") from exc
            except (TimeoutError, URLError) as exc:
                self.backoff()
                timed_out=isinstance(exc,TimeoutError) or isinstance(getattr(exc,"reason",None),TimeoutError)
                raise ProviderError("Could not reach the map provider. Check internet access and retry.",
                                    code="timeout" if timed_out else "network_error") from exc
            except (OSError,ValueError) as exc:
                self.backoff()
                raise ProviderError("Could not read the map provider response.",
                                    code="invalid_response" if isinstance(exc,ValueError) else "network_error") from exc


geocoder,router=Service(),Service()
weather_service,quake_service=Service(6),Service(5)
roads_service=Service(6)
regional_access = RegionalAccessHistory()


def point(value):
    if not isinstance(value,list) or len(value)!=2 or any(type(n) not in (float,int) or not math.isfinite(n) for n in value):
        raise ValueError("Select a place or enter latitude, longitude.")
    lon,lat=value
    if not -180<=lon<=180 or not -85<=lat<=85:
        raise ValueError("Invalid coordinates.")
    return [round(lon,6),round(lat,6)]


def places(payload):
    q=payload.get("q") if isinstance(payload,dict) else None
    if not isinstance(q,str) or not 2<=len(q.strip())<=160:
        raise ValueError("Enter 2 to 160 characters.")
    q=q.strip()
    key=unicodedata.normalize("NFKD",q).encode("ascii","ignore").decode().strip()
    matches=[]
    if len(key)>=2 and INDEX.is_file():
        pattern=key.replace("!","!!").replace("%","!%").replace("_","!_")+"%"
        with closing(sqlite3.connect(INDEX.as_uri()+"?mode=ro",uri=True)) as db:
            rows=db.execute("""SELECT name,state,kind,lon,lat FROM places WHERE search LIKE ? ESCAPE '!'
            ORDER BY (search=? COLLATE NOCASE) DESC,pop DESC,length(search),id LIMIT 12""",(pattern,key))
            matches=[dict(label=f"{n}, {s}",kind=k,xy=[x,y],source="GeoNames") for n,s,k,x,y in rows]
    if Service.offline_demo:
        return dict(matches=matches, notice="Offline demo: matches from the bundled India place index.")
    notice=""
    try:
        args=urlencode(dict(q=q,limit=10,lang="en",lat=26.1,lon=91.7))
        online=geocoder.read(PHOTON+"?"+args)
        extra=[]
        for f in online.get("features",[]):
            props=f.get("properties",{})
            coords=point(f["geometry"]["coordinates"])
            label=", ".join(dict.fromkeys(str(props[k]) for k in ("name","housenumber","street","district","city","state","country") if props.get(k)))
            if label:
                extra.append(dict(label=label,kind=props.get("osm_value","place"),xy=coords,source="OpenStreetMap"))
        matches=extra+matches
    except (ProviderError,KeyError,ValueError,TypeError):
        notice="Online address search unavailable. Showing matches from the India index."
    return dict(matches=matches,notice=notice)


def driving_step(step):
    maneuver = step["maneuver"]
    action = maneuver["type"]
    side = maneuver.get("modifier", "").replace("slight ", "slightly ").replace("uturn", "U-turn")
    road = step.get("name") or step.get("ref")
    if action == "arrive":
        instruction = "Arrive at the destination"
    elif action in ("roundabout", "rotary", "roundabout turn"):
        instruction = "Enter the roundabout"
        if maneuver.get("exit"):
            instruction += f" and take exit {maneuver['exit']}"
    elif action == "depart":
        instruction = "Depart"
    else:
        verb = {"new name": "Continue", "on ramp": "Take the ramp", "off ramp": "Exit",
                "end of road": "At the end of the road, turn", "fork": "Keep"}.get(action, action.capitalize())
        instruction = " ".join(filter(None, (verb, side)))
    if road and action != "arrive":
        instruction += " onto " + road
    return dict(text=instruction, metres=round(step["distance"]))


def online_directions(a, b):
    coords=";".join(f"{lon},{lat}" for lon,lat in (a,b))
    url=f"{OSRM.rstrip('/')}/{coords}?alternatives=true&steps=true&overview=simplified&geometries=geojson&radiuses=1500;1500"
    result=router.read(url)
    if result.get("code")!="Ok" or not result.get("routes"):
        raise ValueError("No driving route found. Try a nearby road entrance.")
    routes=[]
    for r in result["routes"][:2]:
        coords=[point(p) for p in r["geometry"]["coordinates"]]
        km=r["distance"]/1000
        minutes=max(1,round(r["duration"]/60))
        if len(coords)<2 or km<=0:
            raise ValueError("Both points snap to the same road location.")
        legs=r.get("legs", [])
        raw_steps=[s for leg in legs for s in leg.get("steps", [])]
        steps=[driving_step(s) for s in raw_steps]
        drive=freight_minutes(raw_steps,minutes,km)
        detail=[]
        for step in raw_steps:
            for p in step.get("geometry",{}).get("coordinates",[]):
                if not detail or p!=detail[-1]:
                    detail.append(p)
        routes.append(dict(km=round(km,2),drive=drive,rawDrive=minutes,geometry=detail if len(detail)>1 else coords,steps=steps,
                           via=", ".join(leg["summary"] for leg in legs if leg.get("summary"))))
    return dict(routes=routes,snapped=[dict(xy=w["location"],metres=round(w["distance"])) for w in result["waypoints"]],
                profile="OSRM car")


def planned_passages(drive, schedule):
    timeline = trip(dict(drive=drive, stop=schedule["stop"], toll=0, weather=0),
                    schedule["crew"], schedule["limit"], schedule["rest"], False)["timeline"]
    elapsed = []
    for fraction in (.1, .3, .5, .7, .9):
        remaining = drive * fraction
        for event in timeline:
            if event["kind"] == "Driving":
                length = event["end"] - event["start"]
                if remaining <= length:
                    elapsed.append(event["start"] + remaining)
                    break
                remaining -= length
    return elapsed


def enrich_routes(result, now, schedule, *, regional, scenario=False, height=None, weight=None):
    period = int(time() // 900)

    def lookup(service, url):
        if Service.offline_demo:
            raise ProviderError("Live lookups are disabled in offline demo mode.", code="offline")
        return service.read(url, period)

    def assess(route):
        geometry = route["geometry"]
        evidence = conditions(geometry, route["drive"], lambda url: lookup(weather_service, url),
                              lambda url: lookup(quake_service, url), now,
                              planned_passages(route["drive"], schedule), offline=Service.offline_demo)
        previous = {}
        checked = total = 0
        access_error = None
        try:
            samples = evidence.get("checkpoints", [])
            def read_roads(url):
                nonlocal access_error
                try:
                    return lookup(roads_service, url)
                except ProviderError as exc:
                    access_error=exc.code
                    raise
            if regional and route.get("wayIds"):
                ways, previous, checked, total = regional_access.check(route["wayIds"], read_roads, now,
                    require_timestamp=True, height_m=height, weight_t=weight)
                evidence["liveWaysChecked"] = checked
                evidence["liveWaysTotal"] = total
                evidence["priorRoadRestrictions"] = list(previous.values())
                if not checked:
                    ways = None
            else:
                ways = mapped_restriction_ways(geometry, samples, read_roads, height_m=height, weight_t=weight) if samples else None
        except (ProviderError, KeyError, TypeError, ValueError):
            ways = None
        evidence["mappedRoads"] = sorted(set(ways.values())) if ways is not None else None
        if Service.offline_demo:
            evidence["roadAccessStatus"] = "offline"
        elif total:
            evidence["roadAccessStatus"] = "complete" if checked == total else "partial" if checked else "unavailable"
        else:
            # The non-regional check only samples around checkpoints, not the full path.
            evidence["roadAccessStatus"] = "partial" if ways is not None else "unavailable" if samples else "unsupported"
        if access_error or (total and checked != total):
            evidence["roadAccessDetail"] = access_error or "missing_fresh_data"
        route["conditions"] = evidence
        if regional:
            route.update(source="regional", baselineLabel="Regional road-time estimate", scenarioExcluded=scenario)
        return set(ways or {}).union(previous)

    with ThreadPoolExecutor(max_workers=2) as workers:
        return set().union(*workers.map(assess, result["routes"]))


@lru_cache(maxsize=12)
def regional_paths(a, b, height, weight, blocked):
    return regional_directions(a, b, height_m=height, weight_t=weight, blocked_way_ids=blocked, include_spans=True)


def sampled_edge_factors(routes):
    factors = {}
    for route in routes:
        spans = route.pop("_spans", ())
        samples = route["conditions"].get("weatherSamples", [])
        if not spans or not samples:
            continue
        by_section = {int(s["at"] * 5): s["factor"] for s in samples}
        total = spans[-1][1]
        previous = 0.
        for edge, end in spans:
            section = min(4, int((previous + end) / (2 * total) * 5))
            factor = by_section.get(section, 0)
            if factor:
                factors[edge] = max(factors.get(edge, 0), factor)
            previous = end
    return factors


def directions(payload, *, verified_blocked_ways=()):
    if not isinstance(payload, dict):
        raise ValueError("Supply two locations.")
    a, b = point(payload.get("from")), point(payload.get("to"))
    if a == b:
        raise ValueError("Choose two different endpoints.")
    engine = payload.get("engine", "auto")
    vehicle = payload.get("vehicle", {})
    avoid = payload.get("avoidWays", [])
    if engine not in ("auto", "regional", "online") or not isinstance(vehicle, dict):
        raise ValueError("Invalid routing settings.")
    if not isinstance(avoid, list) or len(avoid) > 30 or any(type(v) is not int or not 0 < v < 2**53 for v in avoid):
        raise ValueError("Select up to 30 mapped road sections.")
    height, weight = vehicle.get("heightM"), vehicle.get("weightT")
    for value, maximum in ((height, 12), (weight, 250)):
        if value is not None and (type(value) not in (int,float) or not 0 < value <= maximum):
            raise ValueError("Enter a valid truck height (up to 12 m) and gross weight (up to 250 t).")
    schedule = payload.get("schedule", {})
    if not isinstance(schedule, dict):
        raise ValueError("Invalid crew schedule.")
    schedule = {"crew": 1, "rest": 60, "limit": 420, "stop": 0, **schedule}
    for key, low, high in (("crew", 1, 2), ("limit", 30, 1440), ("rest", 5, 1440), ("stop", 0, 10080)):
        schedule[key] = number(schedule, key, low, high, integer=True)
    required = bool(avoid or verified_blocked_ways or height is not None or weight is not None or engine == "regional")
    blocked = set(avoid).union(verified_blocked_ways)

    def search(ids):
        return deepcopy(regional_paths(tuple(a), tuple(b), height, weight, tuple(sorted(ids))))

    result = search(blocked) if engine != "online" else None
    now = datetime.now(timezone.utc)
    if result is None:
        if Service.offline_demo:
            raise ValueError("The offline demo needs two connected points inside the Northeast road network. Try Guwahati to Shillong.")
        if required:
            if verified_blocked_ways:
                raise ValueError("The local closure desk has active exclusions. Use a route within the regional road network so those exclusions can be applied.")
            raise ValueError("These vehicle or exclusion settings require a route within regional coverage.")
        result = online_directions(a, b)
        enrich_routes(result, now, schedule, regional=False)
        result.update(engine="online", routingNote="Online driving directions. Regional truck checks are unavailable on this journey.")
        return result
    result.update(engine="regional", routingNote="Calculated on the downloaded Northeast road network.")
    found = enrich_routes(result, now, schedule, regional=True, scenario=bool(avoid), height=height, weight=weight)
    if found - blocked:
        previous = {row["wayId"]: row for route in result["routes"]
                    for row in route["conditions"].get("priorRoadRestrictions", [])}
        try:
            detour = search(blocked | found)
        except ValueError:
            detour = None
        if detour:
            blocked.update(found)
            found = enrich_routes(detour, now, schedule, regional=True, scenario=bool(avoid), height=height, weight=weight)
            detour.update(engine="regional", routingNote="Recalculated after excluding mapped restricted roads. New candidates were checked again.")
            result = detour
        else:
            result["routingNote"] = "A mapped restriction was found. No additional detour was found after excluding the affected roads."
        if previous:
            example = next(iter(previous.values()))
            result["routingNote"] = ("The detour search excluded roads with current or previously observed access restrictions. "
                                     if detour else "No additional detour was found around the flagged roads. ")
            result["routingNote"] += (f"Awaiting a fresh access check on {len(previous)} road "
                                      f"{'section' if len(previous) == 1 else 'sections'}, including {example['label']} "
                                      f"(last observation {example['observedAt']}).")
    factors = sampled_edge_factors(result["routes"])
    if factors:
        try:
            wet_search = regional_directions(a, b, height_m=height, weight_t=weight,
                                            blocked_way_ids=blocked | found, weather_factors=factors)
        except ValueError:
            wet_search = None
        if wet_search:
            candidate = wet_search["routes"][0]
            if all(candidate["geometry"] != r["geometry"] for r in result["routes"]):
                enrich_routes(wet_search, now, schedule, regional=True, scenario=bool(avoid), height=height, weight=weight)
                candidate["weatherAlternative"] = True
                result["routes"].append(candidate)
                result["routingNote"] += " A forecast-weighted graph search found another path. Its own forecast and road checks are shown below."
            else:
                result["routingNote"] += " The forecast-weighted search selected an existing candidate."
    if Service.offline_demo:
        result["routingNote"] += " Offline demo: live forecasts and road access are not checked."
    return result
