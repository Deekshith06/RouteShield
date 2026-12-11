"""Run from backend: python -m tools.train_rain. Exports portable logistic coefficients."""
from datetime import date,timedelta
import hashlib
import json
import math
import statistics

from ner.weather import MODEL, WEATHER, features, probability

DATA_URL = ("https://archive-api.open-meteo.com/v1/archive?latitude=25.58&longitude=91.89"
            "&start_date=2015-01-01&end_date=2025-12-31&daily=precipitation_sum&models=era5&timezone=Asia%2FKolkata")


def samples_from_archive(dataset):
    days = [date.fromisoformat(s) for s in dataset["daily"]["time"]]
    rain = dataset["daily"]["precipitation_sum"]
    if len(days)!=len(rain) or any(b-a != timedelta(days=1) for a,b in zip(days,days[1:])) or dataset["daily_units"]["precipitation_sum"]!="mm":
        raise ValueError("Invalid daily ERA5 archive")
    samples=[]
    for i in range(7,len(days)):
        window=rain[i-7:i+1]
        if all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in window):
            samples.append((days[i],features(days[i],window[:-1]),int(window[-1]>=10)))
    return samples


def fit_logistic(fit):
    means=list(map(statistics.mean,zip(*(r[1] for r in fit))))
    scales=list(map(statistics.pstdev,zip(*(r[1] for r in fit))))
    matrix=[[1.,*((v-m)/s for v,m,s in zip(x,means,scales))] for _,x,_ in fit]
    weights=[0.]*(len(means)+1)
    for _ in range(320):
        grad=[0.]*len(weights)
        for row,(_,_,label) in zip(matrix,fit):
            pred=1/(1+math.exp(-sum(w*v for w,v in zip(weights,row))))
            for j,v in enumerate(row):
                grad[j]+=(pred-label)*v
        weights=[w-.3*(g/len(fit)+(.001*w if j else 0)) for j,(w,g) in enumerate(zip(weights,grad))]
    return dict(intercept=weights[0],weights=weights[1:],means=means,scales=scales)


def train(full=False):
    raw = WEATHER.read_bytes()
    dataset = json.loads(raw)
    samples = samples_from_archive(dataset)
    fit=samples if full else [r for r in samples if r[0].year<2023]
    test=[r for r in samples if r[0].year>=2023]
    card=dict(fit_logistic(fit),method="L2 logistic regression",threshold_mm=10,
        features=["Annual sine","Annual cosine","Previous day rain (log1p)","3-day mean rain (log1p)","7-day mean rain (log1p)"],
        raw_days=len(dataset["daily"]["time"]),train_days=len(fit),test_days=len(test),
        train_start=str(fit[0][0]),train_end=str(fit[-1][0]),test_start=str(test[0][0]),test_end=str(test[-1][0]),
        data_url=DATA_URL,sha256=hashlib.sha256(raw).hexdigest(),grid=[dataset["latitude"],dataset["longitude"]])
    if full:
        for key in ("test_start","test_end","test_days"):
            del card[key]
        MODEL.with_name("rain_full.json").write_text(json.dumps(card,indent=2)+"\n",encoding="utf-8")
        print(f"Final fit used {len(fit)} eligible daily targets.")
        return
    monthly={m:statistics.mean(y for d,_,y in fit if d.month==m) for m in range(1,13)}
    card["brier"]=statistics.mean((probability(card,x)-y)**2 for _,x,y in test)
    card["baseline_brier"]=statistics.mean((monthly[d.month]-y)**2 for d,_,y in test)
    card["test_events"]=sum(y for _,_,y in test)
    MODEL.write_text(json.dumps(card,indent=2)+"\n",encoding="utf-8")
    print(f"{len(fit)} train / {len(test)} test. Brier {card['brier']:.4f}; monthly baseline {card['baseline_brier']:.4f}.")


if __name__=="__main__":
    train()
    train(full=True)
