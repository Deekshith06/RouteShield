"""Catalog-report frequency given antecedent rainfall. Uses Python's standard library."""
import bisect
import csv
import gzip
import hashlib
import json
import math
from collections import defaultdict
from datetime import date,timedelta
from functools import lru_cache
from pathlib import Path

OBS=Path(__file__).with_name("observations")
CARD=OBS/"landslide_model.json"


def grid(lat,lon):
    return (round(lat*4)/4,round(lon*4)/4)


def bucket(card,recent,older):
    return bisect.bisect_right(card["cuts24"],recent)*5+bisect.bisect_right(card["cuts48"],older)


def fit(rows):
    def cuts(i):
        values=sorted(r[i] for r in rows)
        return [values[int(len(values)*p)] for p in (.4,.7,.85,.95)]
    card=dict(cuts24=cuts(1),cuts48=cuts(2))
    groups=defaultdict(list)
    prior=sum(r[3] for r in rows)/len(rows)
    for _,recent,older,y in rows:
        groups[bucket(card,recent,older)].append(y)
    rates=[(sum(groups[i])+50*prior)/(len(groups[i])+50) for i in range(25)]
    card["rates"]=rates
    card["ranks"]=[sum(len(groups[j]) for j in range(25) if rates[j]<rate)/len(rows) for rate in rates]
    return card


def observations():
    event_file=OBS/"nasa_landslides.csv"
    weather_file=OBS/"era5_landslide_sites.json.gz"
    with event_file.open(encoding="utf-8") as f:
        events={(float(r["grid_lat"]),float(r["grid_lon"]),r["date"]) for r in csv.DictReader(f)}
    with gzip.open(weather_file,"rt",encoding="utf8") as f:
        archive=json.load(f)
    rows=[]
    for (lat,lon),s in zip(archive["sites"],archive["results"],strict=True):
        if [lat,lon]!=[s["latitude"],s["longitude"]]: raise ValueError("Weather grid mismatch")
        rain=s["daily"]["precipitation_sum"];days=s["daily"]["time"]
        for i in range(3,len(days)):
            v=rain[i-3:i]
            if any(x is None or not math.isfinite(x) or x<0 for x in v):continue
            if date.fromisoformat(days[i])-date.fromisoformat(days[i-3])!=timedelta(days=3):continue
            rows.append((days[i],v[2],v[0]+v[1],int((lat,lon,days[i]) in events),lat,lon))
    return rows,archive["sites"]


def train():
    observations_by_day,sites=observations()
    rows=[r[:4] for r in observations_by_day]
    early=[r for r in rows if r[0]<'2015'];late=[r for r in rows if r[0]>='2015']
    card=fit(early)
    seasonal=defaultdict(list)
    for d,_,_,y in early:seasonal[d[5:7]].append(y)
    def brier(pairs):return math.fsum((y-p)**2 for y,p in pairs)/len(late)
    metrics=dict(train=len(early),test=len(late),train_reports=sum(r[3] for r in early),
                 test_reports=sum(r[3] for r in late),
                 yearly={str(y):sum(r[3] for r in rows if r[0].startswith(str(y))) for y in range(2007,2017)},
                 brier=brier((y,card["rates"][bucket(card,a,b)]) for _,a,b,y in late),
                 seasonal_brier=brier((y,sum(seasonal[d[5:7]])/len(seasonal[d[5:7]])) for d,_,_,y in late))
    final=dict(fit(rows),version=1,sites=sites,metrics=metrics,
               sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (OBS/"nasa_landslides.csv",OBS/"era5_landslide_sites.json.gz")})
    return final


@lru_cache(maxsize=1)
def published():
    return json.loads(CARD.read_bytes())


if __name__=="__main__":
    result=train()
    CARD.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    print(result["metrics"])
