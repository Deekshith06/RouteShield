"""Exact two-outcome comparison using minutes and explicit scenario assumptions."""
import math
import json
from functools import lru_cache
from pathlib import Path
from .weather import replay, forecast


@lru_cache(maxsize=1)
def pilot_routes():
    return json.loads(Path(__file__).with_name("dispatch_pilot.json").read_bytes())["pilots"]


def number(obj, key, low, high, *, integer=False):
    value = obj.get(key)
    if type(value) not in (int, float) or not low <= value <= high or (integer and int(value) != value):
        raise ValueError(f"{key} must be {'an integer' if integer else 'a number'} between {low} and {high}.")
    return int(value) if integer else value


def flag(obj, key):
    if type(obj.get(key)) is not bool:
        raise ValueError(f"{key} must be true or false.")
    return obj[key]


def trip(route, crew, limit, rest, held):
    # Each driver starts fresh. Off-duty time (including as passenger) is
    # contiguous qualifying rest in this illustrative policy.
    duty = [0] * crew
    off = [0] * crew
    driver = 0
    clock = 0
    timeline = []

    def step(kind, minutes, resting, who=None):
        nonlocal clock
        if not minutes:
            return
        for i in range(crew):
            off[i] = off[i] + minutes if i in resting else 0
            if off[i] >= rest:
                duty[i] = 0
        timeline.append(dict(kind=kind, start=clock, end=clock + minutes, driver=who))
        clock += minutes

    def travel(remaining):
        nonlocal driver
        while remaining:
            if duty[driver] >= limit:
                available = [i for i in range(crew) if duty[i] < limit]
                if available:
                    driver = available[0]
                else:
                    step("Crew rest", min(rest - t for t in off), range(crew))
                    driver = next(i for i in range(crew) if duty[i] == 0)
            chunk = min(remaining, limit - duty[driver])
            step("Driving", chunk, [i for i in range(crew) if i != driver], driver + 1)
            duty[driver] += chunk
            remaining -= chunk

    # All sample events occur at one declared midpoint in the moving-time profile.
    first = route["drive"] // 2
    travel(first)
    step("Weather hold", route["weather"], [])
    step("Toll queue", route["toll"], [])
    if held:
        step("Inspection", route["hold"], range(crew) if route["qualifies"] else [])
    step("Planned stop", route["stop"], [])
    travel(route["drive"] - first)
    return dict(elapsed=clock, timeline=timeline)


def compare_journeys(payload):
    if not isinstance(payload, dict):
        raise ValueError("Expected a journey object.")
    crew = number(payload, "crew", 1, 2, integer=True)
    limit = number(payload, "limit", 30, 1440, integer=True)
    rest = number(payload, "rest", 5, 1440, integer=True)
    deadline = number(payload, "deadline", 1, 43200, integer=True)
    beta = number(payload, "beta", 0, 10)
    routes = payload.get("routes")
    if not isinstance(routes, list) or not 1 <= len(routes) <= 4:
        raise ValueError("Supply one to four candidate routes.")
    day = payload.get("weather_date")
    wet_probability = (forecast(day,payload["rain_history"]) if "rain_history" in payload
                       else replay(day) if day is not None else 1.)
    hazard_weight = number(payload,"hazard_weight",0,10000) if "hazard_weight" in payload else 0
    pilot = None
    if "endpoints" in payload:
        from .road_network import directions
        pilot=directions(payload["endpoints"])["routes"]
        if len(routes)!=len(pilot):
            raise ValueError("Reload the route candidates.")
    elif "pilot_index" in payload:
        pilot = pilot_routes()[number(payload,"pilot_index",0,len(pilot_routes())-1,integer=True)]["routes"]
        if len(routes)!=len(pilot):
            raise ValueError("Supply both pilot candidates.")
    elif hazard_weight:
        raise ValueError("Hazard weighting requires a mapped pilot.")
    results = []
    names = set()
    for index,item in enumerate(routes):
        if not isinstance(item, dict):
            raise ValueError("Invalid route.")
        name = item.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or name.strip() in names:
            raise ValueError("Give each candidate a distinct name of 1–64 characters.")
        name = name.strip()
        names.add(name)
        closed = flag(item, "closed")
        route = {key: number(item, key, int(key == "drive"), 43200 if key == "drive" else 10080, integer=True)
                 for key in ("drive", "toll", "hold", "stop", "weather")}
        route["qualifies"] = flag(item, "qualifies")
        exposure=0.
        if pilot is not None:
            candidate=pilot[index]
            if candidate["name"]!=name or candidate["drive"]!=route["drive"]:
                raise ValueError("Pilot candidates changed. Reload the map.")
            exposure=candidate["exposure_upper"]
        chance = number(item, "chance", 0, 100) / 100
        if closed:
            results.append(dict(name=name, closed=True))
            continue
        outcomes = []
        weather_states=[(True,1.)] if day is None or not route["weather"] else [(True,wet_probability),(False,1-wet_probability)]
        for wet,wp in weather_states:
            for held, ip in ((False, 1 - chance), (True, chance)):
                if wp*ip > 0:
                    outcomes.append(dict(**trip(dict(route,weather=route["weather"] if wet else 0),crew,limit,rest,held),
                                         wet_hold=bool(wet and route["weather"]),inspection=held,probability=wp*ip))
        mean = sum(s["elapsed"] * s["probability"] for s in outcomes)
        late = sum(max(0, s["elapsed"] - deadline) * s["probability"] for s in outcomes)
        on_time = sum(s["probability"] for s in outcomes if s["elapsed"] <= deadline)
        cumulative = 0
        for s in sorted(outcomes, key=lambda s: s["elapsed"]):
            cumulative += s["probability"]
            if cumulative >= .9 - 1e-12:
                p90 = s["elapsed"]
                break
        results.append(dict(name=name, closed=False, mean=mean, p90=p90, late=late,
                            on_time=on_time, score=mean + beta * late + hazard_weight*exposure, outcomes=outcomes))
    feasible = [r for r in results if not r["closed"]]
    best = min((r["score"] for r in feasible), default=None)
    return dict(routes=results, recommended=[r["name"] for r in feasible if math.isclose(r["score"], best)],
                basis=("Full-data rainfall fit and scenario delays" if "rain_history" in payload or day=="archive-next-day" else
                       "Historical rainfall replay and scenario delays" if day else "User-specified scenarios"),
                weather_date=day, rain_probability=wet_probability if day else None, unit="minutes")
