"""Regional exposure inferred from catalog years, and historical rain-day frequency."""
import bisect
import csv
from functools import lru_cache
import json
import math
from pathlib import Path

from .corridor import delta
from .landslide import OBS


@lru_cache(maxsize=1)
def model():
    return json.loads(Path(__file__).with_name("hazard_history.json").read_bytes())


@lru_cache(maxsize=1)
def reports():
    with (OBS/"nasa_landslides.csv").open(encoding="utf8") as f:
        return [(float(r["longitude"]),float(r["latitude"]),r) for r in csv.DictReader(f)]


def along_route(points, cumulative, month):
    card=model()
    total=cumulative[-1]
    peaks={}
    wet=None
    covered=0
    matches={}
    count=max(2,math.ceil(total/5000)+1)
    for n in range(count):
        fraction=n/(count-1)
        d=fraction*total
        i=min(len(points)-2,bisect.bisect_right(cumulative,d)-1)
        t=(d-cumulative[i])/max(.00001,cumulative[i+1]-cumulative[i])
        x,y=(a+(b-a)*t for a,b in zip(points[i],points[i+1]))
        at=round(d/1000)
        if 90.7<x<94.85 and 23<y<26.85:
            for lon,lat,r in reports():
                if abs(lon-x)>.12 or abs(lat-y)>.1:continue
                distance=math.hypot(*delta((x,y),(lon,lat)))/1000
                if distance<=10 and distance<matches.get(r["event_id"],{}).get("distance",math.inf):
                    matches[r["event_id"]]=dict(id=r["event_id"],date=r["date"],title=r["title"],km=at,distance=distance)
        if 67<=x<98 and 6<=y<38:
            covered+=1
            key=f"{math.floor(x)},{math.floor(y)}"
            for catalog in ("gdis","quakes"):
                for kind,obs in card[catalog]["cells"].get(key,{}).items():
                    if kind=="earthquake":continue  # use instrument-recorded USGS history
                    if kind not in peaks or obs["rate"]>peaks[kind]["rate"]:
                        peaks[kind]=dict(**obs,kind=kind.strip(),km=at,start=card[catalog]["start"],end=card[catalog]["end"])
        site=min(card["rain"],key=lambda s:math.hypot(*delta((x,y),(s["x"],s["y"]))))
        if math.hypot(*delta((x,y),(site["x"],site["y"])))<=35000:
            rainy,days=site["months"][month-1]
            if days and (wet is None or rainy/days>wet["rate"]):
                wet=dict(rate=rainy/days,km=at,days=days,rainy=rainy)
    return dict(regionalCoverage=round(100*covered/count),events=sorted(peaks.values(),key=lambda p:-p["rate"]),
                rain=wet,month=month,nearbyReports=sorted(matches.values(),key=lambda r:r["distance"])[:3])
