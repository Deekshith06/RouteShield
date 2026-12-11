"""Fit regional catalog-occurrence and seasonal rainfall baselines with temporal holdouts."""
from collections import defaultdict
import csv
import io
import json
import math
from pathlib import Path
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[2]
DATA=ROOT/"datasets"


def cell(x,y):
    return f"{math.floor(x)},{math.floor(y)}"


def fit_events(rows,start,split,end):
    years=defaultdict(set)
    for x,y,kind,year in rows:
        if 67<=x<98 and 6<=y<38 and start<=year<=end:
            years[(cell(x,y),kind)].add(year)
    kinds=sorted({k for _,k in years})
    cells=[cell(x,y) for x in range(67,98) for y in range(6,38)]
    fitted={};scores={}
    for k in kinds:
        train_n=split-start
        pooled=sum(sum(y<split for y in ys) for (_,kind),ys in years.items() if kind==k)/(train_n*len(cells))
        all_rate=sum(len(ys) for (_,kind),ys in years.items() if kind==k)/((end-start+1)*len(cells))
        score=baseline=0.
        for c in cells:
            ys=years.get((c,k),set())
            pred=(sum(y<split for y in ys)+5*pooled)/(train_n+5)
            for year in range(split,end+1):
                score+=(pred-(year in ys))**2
                baseline+=(pooled-(year in ys))**2
            if ys:
                fitted.setdefault(c,{})[k]=dict(years=len(ys),rate=round((len(ys)+5*all_rate)/(end-start+6),4))
        n=len(cells)*(end-split+1)
        scores[k]=dict(brier=round(score/n,6),pooled=round(baseline/n,6))
    return dict(start=start,end=end,holdoutFrom=split,scores=scores,cells=fitted)


def train():
    with ZipFile(DATA/"gdis.zip") as z:
        with z.open(next(n for n in z.namelist() if n.endswith(".csv"))) as file:
            disasters=fit_events(((float(r["longitude"]),float(r["latitude"]),r["disastertype"],int(r["year"]))
                                 for r in csv.DictReader(io.TextIOWrapper(file,encoding="utf-8-sig"))),1960,2009,2018)
    with (DATA/"quakes.csv").open(encoding="utf-8-sig") as f:
        quakes=fit_events(((float(r["longitude"]),float(r["latitude"]),"M4.5+ earthquake",int(r["time"][:4]))
                          for r in csv.DictReader(f)),2000,2020,2025)
    rain=[]
    for site in json.loads((DATA/"corridor_daily_rain.json").read_bytes())["sites"]:
        months=[[0,0] for _ in range(12)]
        for date,mm in zip(site["daily"]["time"],site["daily"]["precipitation_sum"]):
            if mm is not None:
                m=months[int(date[5:7])-1];m[0]+=mm>=10;m[1]+=1
        rain.append(dict(x=site["longitude"],y=site["latitude"],months=months))
    result=dict(gdis=disasters,quakes=quakes,rain=rain)
    (ROOT/"backend/ner/hazard_history.json").write_text(json.dumps(result,separators=(",",":")),encoding="utf-8")
    print("Populated cells:",len(disasters["cells"]),len(quakes["cells"]),"rain sites:",len(rain))
    print(disasters["scores"],quakes["scores"])


if __name__=="__main__":
    train()
