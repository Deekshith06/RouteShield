"""CPU-only inference for the Shillong retrospective precipitation model."""
from datetime import date
from functools import lru_cache
import json
import math
from pathlib import Path

ROOT = Path(__file__).parent
MODEL = ROOT / "rain_model.json"
WEATHER = ROOT / "shillong_era5.json"


def features(day, previous):
    angle = 2 * math.pi * (day.timetuple().tm_yday - 1) / 365.25
    return [math.sin(angle), math.cos(angle), math.log1p(previous[-1]),
            math.log1p(sum(previous[-3:]) / 3), math.log1p(sum(previous) / 7)]


def probability(model, values):
    linear = model["intercept"] + sum(w * (v - m) / s for w,v,m,s in
        zip(model["weights"], values, model["means"], model["scales"]))
    return 1 / (1 + math.exp(-max(-40, min(40, linear))))


@lru_cache(maxsize=1)
def archive():
    data = json.loads(WEATHER.read_bytes())["daily"]
    return dict(zip(data["time"],data["precipitation_sum"]))


@lru_cache(maxsize=1)
def model():
    return json.loads(MODEL.read_bytes())


def research():
    from .landslide import published
    return dict(model(),landslide=published()["metrics"],experiment=json.loads((ROOT/"route_experiment.json").read_bytes()))


def forecast(target,history):
    card=json.loads(MODEL.with_name("rain_full.json").read_bytes())
    if not isinstance(target,str) or target<=card["train_end"]:
        raise ValueError("Choose a prediction date after the final training period.")
    if not isinstance(history,list) or len(history)!=7 or any(type(v) not in (float,int) or not 0<=v<=5000 for v in history):
        raise ValueError("Enter seven daily precipitation totals in mm, oldest first.")
    return probability(card,features(date.fromisoformat(target),history))


def replay(day_string):
    if day_string=="archive-next-day":
        card=json.loads(MODEL.with_name("rain_full.json").read_bytes())
        last=date.fromisoformat(card["train_end"])
        recent=[archive()[date.fromordinal(last.toordinal()-k).isoformat()] for k in range(6,-1,-1)]
        return forecast(date.fromordinal(last.toordinal()+1).isoformat(),recent)
    card = model()
    if not isinstance(day_string,str) or not card["test_start"] <= day_string <= card["test_end"]:
        raise ValueError("Choose a date within the held-out weather period.")
    day = date.fromisoformat(day_string)
    if day.isoformat() != day_string:
        raise ValueError("Use a YYYY-MM-DD replay date.")
    previous = [archive().get(date.fromordinal(day.toordinal()-offset).isoformat()) for offset in range(7,0,-1)]
    if any(v is None for v in previous):
        raise ValueError("Weather history is incomplete for this date.")
    return probability(card,features(day,previous))
