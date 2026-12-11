"""Transparent freight planning assumptions and geographic evidence for a road candidate."""
import bisect
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import math
from .landslide import published, grid, bucket
from . import live_weather
from pathlib import Path
from urllib.parse import urlencode


def delta(a, b):
    return ((b[0]-a[0])*111200*math.cos(math.radians((a[1]+b[1])/2)),
            (b[1]-a[1])*111200)


def lengths(points):
    return [math.hypot(*delta(a,b)) for a,b in zip(points,points[1:])]


def freight_minutes(steps, road_minutes, km):
    # Model assumptions in SI units. Never speed up a provider step.
    seconds=0.
    for step in steps:
        pts=step.get("geometry",{}).get("coordinates",[])
        lens=lengths(pts)
        speed=[60/3.6]*len(pts)
        for i in range(1,len(pts)-1):
            a,b=delta(pts[i-1],pts[i]),delta(pts[i],pts[i+1])
            cross=abs(a[0]*b[1]-a[1]*b[0])
            if cross>0.01:
                radius=lens[i-1]*lens[i]*math.hypot(a[0]+b[0],a[1]+b[1])/(2*cross)
                speed[i]=min(speed[i],max(2,math.sqrt(radius*1.0)))
        for i,d in enumerate(lens):
            speed[i+1]=min(speed[i+1],math.sqrt(speed[i]**2+2*.6*d))
        for i in reversed(range(len(lens))):
            speed[i]=min(speed[i],math.sqrt(speed[i+1]**2+2*1.0*lens[i]))
        seconds+=max(step.get("duration",0),step["distance"]/(60/3.6),
                     sum(2*d/(v+w) for d,v,w in zip(lens,speed,speed[1:])))
    return max(road_minutes,math.ceil(km),math.ceil(seconds/60))


@lru_cache(maxsize=1)
def lhasa():
    return json.loads(Path(__file__).with_name("lhasa_clip.json").read_bytes())


INDIA_TIME = timezone(timedelta(hours=5, minutes=30))


def nonnegative(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def weather_at_passage(site, passage):
    hourly = site["hourly"]
    times = hourly["time"]
    if not times or not all(nonnegative(t) for t in times):
        return None
    if any(a >= b for a, b in zip(times, times[1:])):
        return None
    # All three Open-Meteo variables describe the hour ENDING at the timestamp.
    index = bisect.bisect_left(times, passage)
    if index == len(times) or times[index] - passage >= 3600:
        return None
    columns = [hourly[name] for name in ("precipitation", "snowfall", "wind_gusts_10m")]
    if any(len(column) != len(times) for column in columns):
        return None
    values = [column[index] for column in columns]
    if not all(nonnegative(v) for v in values):
        return None
    rain, snow, gust = values
    if snow >= .5 or rain >= 7.5 or gust >= 65:
        factor = .30
    elif snow > 0 or rain >= 2.5 or gust >= 50:
        factor = .15
    else:
        factor = 0
    return dict(rain=rain, snow=snow, gust=gust, factor=factor,
                passageAt=datetime.fromtimestamp(passage, timezone.utc).isoformat(timespec="seconds"),
                validAt=datetime.fromtimestamp(times[index], timezone.utc).isoformat(timespec="seconds"))


def landslide_at_passage(model, site, point, passage):
    if grid(site["latitude"], site["longitude"]) != grid(point[1], point[0]):
        return None
    daily = site["daily"]
    by_date = {datetime.fromtimestamp(t, INDIA_TIME).date(): v
               for t, v in zip(daily["time"], daily["precipitation_sum"])}
    date = datetime.fromtimestamp(passage, INDIA_TIME).date()
    prior = [by_date.get(date - timedelta(days=k)) for k in (1, 2, 3)]
    if not all(nonnegative(v) for v in prior):
        return None
    band = bucket(model, prior[0], prior[1] + prior[2])
    return round(100 * model["ranks"][band])


def conditions(points, minutes, read_forecast, read_quakes, now, passage_minutes=None, *, offline=None, forecast_cache=None):
    ds=lengths(points)
    cumulative=[0.]
    for d in ds:
        cumulative.append(cumulative[-1]+d)
    fractions=[.1,.3,.5,.7,.9]
    passages = passage_minutes or [minutes * f for f in fractions]
    samples=[]
    for f in fractions:
        pos=f*cumulative[-1]
        i=min(len(ds)-1,bisect.bisect_right(cumulative,pos)-1)
        t=(pos-cumulative[i])/ds[i] if ds[i] else 0
        samples.append([a+t*(b-a) for a,b in zip(points[i],points[i+1])])
    tile=lhasa()
    tr=tile["transform"]
    scored=0.;peak=None
    for a,b,d in zip(points,points[1:],ds):
        lon,lat=((p+q)/2 for p,q in zip(a,b))
        col,row=math.floor((lon-tr[3])/tr[0]),math.floor((lat-tr[7])/tr[5])
        val=tile["cells"].get(f"{row},{col}")
        if val is not None:
            scored+=d;peak=val if peak is None else max(peak,val)
    evidence=dict(checked=now.isoformat(timespec="minutes"),weatherMinutes=0,weatherSamples=[],quakeAlerts=[],
                  hazardDate=tile["date"],coverage=round(100*scored/max(1,cumulative[-1]),1),peak=peak)
    from .history import along_route
    evidence["history"]=along_route(points,cumulative,now.astimezone(INDIA_TIME).month)
    evidence["roadReports"]=None
    evidence["checkpoints"]=samples
    args=dict(latitude=",".join(f"{p[1]:.3f}" for p in samples),longitude=",".join(f"{p[0]:.3f}" for p in samples),
              hourly="precipitation,snowfall,wind_gusts_10m",forecast_days=min(16,2+int(max(passages))//1440),timeformat="unixtime",timezone="GMT")
    from .wide_map import ProviderError
    landslide=published()
    covered=[list(grid(lat,lon)) in landslide["sites"] for lon,lat in samples]
    evidence["landslideChecks"]=[]
    evidence["landslideCovered"]=sum(covered)
    if any(covered):
        args.update(past_days=3,daily="precipitation_sum",timezone="Asia/Kolkata")
    url = "https://api.open-meteo.com/v1/forecast?" + urlencode(args, safe=",")
    fetched_at = live_weather.time()
    # Offline is explicitly provided by the user-facing route service. Isolated
    # analysis callers can supply a cache, or call without persistent side effects.
    persistent = offline is not None or forecast_cache is not None
    cache = forecast_cache or (live_weather.ForecastCache() if persistent else live_weather.NoCache())
    prior = cache.read(url, fetched_at)
    if offline:
        primary, forecast_detail = prior, "offline"
    else:
        primary, forecast_detail = live_weather.primary_forecast(url, read_forecast, fetched_at, cache)
    is_offline = offline or forecast_detail == "offline"
    primary_fresh = (primary and not is_offline and not forecast_detail and fetched_at < primary["expires"])
    fresh_count = 0
    unfilled = []
    sources = {}
    for idx, (f, elapsed, point, is_covered) in enumerate(zip(fractions, passages, samples, covered)):
        passage = now.timestamp() + 60 * elapsed
        site = primary["data"][idx] if primary else None
        try:
            sample = weather_at_passage(site, passage)
        except (KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
            sample = None
        if sample is not None and primary_fresh:
            label = live_weather.source(primary, "fresh")
            sources[tuple(label.items())] = label
            fresh_count += 1
            evidence["weatherSamples"].append(dict(at=f, **sample, source=label))
        if not primary_fresh or sample is None:
            unfilled.append((f, passage, point, sample, site, idx))
        if is_covered and primary_fresh:
            try:
                rank = landslide_at_passage(landslide, site, point, passage)
            except (KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
                rank = None
            if rank is not None:
                evidence["landslideChecks"].append(dict(at=f, rank=rank))
    if persistent and primary_fresh and fresh_count:
        cache.write(url, primary, fetched_at)
    # A different numerical model can cover a gap in Best Match, but still uses the
    # same API host. Never spend another request on known outage/backoff errors.
    gfs_url = url + "&models=gfs_seamless"
    if is_offline or forecast_detail not in (None, "invalid_response"):
        gfs = cache.read(gfs_url, fetched_at)
        gfs_fresh = False
    elif persistent and unfilled:
        gfs, gfs_error = live_weather.primary_forecast(gfs_url, read_forecast, fetched_at, cache,
                                                      dataset="noaa-gfs")
        gfs_fresh = gfs and not gfs_error and fetched_at < gfs["expires"]
    else:
        gfs, gfs_fresh = None, False
    still_missing = []
    gfs_count = 0
    for item in unfilled:
        f, passage, point, old_sample, _, idx = item
        try:
            sample = weather_at_passage(gfs["data"][idx], passage) if gfs else None
        except (KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
            sample = None
        if sample is not None and gfs_fresh:
            label = live_weather.source(gfs, "fresh")
            sources[tuple(label.items())] = label
            evidence["weatherSamples"].append(dict(at=f, **sample, source=label))
            gfs_count += 1
            fresh_count += 1
        else:
            still_missing.append((f, passage, point, old_sample, sample, idx))
    if gfs_count:
        cache.write(gfs_url, gfs, fetched_at)
    unfilled = still_missing
    evidence["weatherSamples"].sort(key=lambda sample: sample["at"])
    partial, stale = [], []
    alternate = (live_weather.met_forecasts([item[2] for item in unfilled], fetched_at, cache, offline=is_offline)
                 if persistent else [None] * len(unfilled))
    for (f, passage, _, old_sample, gfs_sample, idx), other in zip(unfilled, alternate):
        fallback = live_weather.met_at_passage(other["data"], passage) if other else None
        if fallback is not None and not is_offline and fetched_at < other["expires"]:
            label = live_weather.source(other, "fresh")
            sources[tuple(label.items())] = label
            partial.append(dict(at=f, **fallback, source=label))
            continue
        if old_sample is None and prior and prior is not primary:
            try:
                old_sample = weather_at_passage(prior["data"][idx], passage)
            except (KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
                pass
        if old_sample is not None:
            label = live_weather.source(prior if primary_fresh else primary, "stale")
        elif gfs_sample is not None:
            old_sample, label = gfs_sample, live_weather.source(gfs, "stale")
        elif fallback is not None:
            old_sample, label = fallback, live_weather.source(other, "stale")
        else:
            continue
        sources[tuple(label.items())] = label
        stale.append(dict(at=f, **{k: v for k, v in old_sample.items() if k != "factor"}, source=label))
    evidence["forecastPartialPoints"] = len(partial)
    evidence["forecastStalePoints"] = len(stale)
    evidence["forecastPartialSamples"] = partial
    evidence["forecastStaleSamples"] = stale
    evidence["forecastSources"] = list(sources.values())
    evidence["forecastStatus"] = ("offline" if is_offline else "complete" if fresh_count==len(samples)
                                  else "partial" if fresh_count or partial else "unavailable")
    if fresh_count < len(samples):
        evidence["forecastDetail"] = forecast_detail or "missing_passage_forecast"
    evidence["weatherMinutes"] = round(minutes / len(fractions) * sum(
        sample["factor"] for sample in evidence["weatherSamples"] + partial))
    try:
        feed=read_quakes("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_week.geojson")
        if abs(now.timestamp()-feed["metadata"]["generated"]/1000)>86400:raise ValueError("Stale feed")
        for feature in feed["features"]:
            epicentre=feature["geometry"]["coordinates"][:2]
            for a,b in zip(points,points[1:]):
                x,y=delta(a,epicentre);dx,dy=delta(a,b)
                t=max(0,min(1,(x*dx+y*dy)/max(1,dx*dx+dy*dy)))
                if math.hypot(x-t*dx,y-t*dy)<=50000:
                    evidence["quakeAlerts"].append(feature["properties"]["title"]);break
        evidence["quakeChecked"]=True
    except (ProviderError,ValueError,KeyError,TypeError,IndexError):
        evidence["quakeChecked"]=False
    return evidence
