"""Reproduce paired Brier differences and calendar-block intervals in the manuscript."""
from collections import defaultdict
from datetime import date
import math
import random
from statistics import mean

from ner.landslide import observations, fit, bucket
from ner.weather import archive, features, model, probability


def interval(differences):
    # Resample consecutive days, keeping every cell on a sampled day together.
    rng = random.Random(421)
    n = len(differences)
    block = 14
    samples = []
    values = differences + differences[:block]
    blocks = [sum(values[i:i+block]) for i in range(n)]
    full, partial = divmod(n, block)
    for _ in range(5000):
        total = sum(blocks[rng.randrange(n)] for _ in range(full))
        start = rng.randrange(n)
        samples.append((total + sum(values[start:start+partial])) / n)
    samples.sort()
    return samples[124], samples[4874]


def report(name, rows):
    daily = defaultdict(list)
    for day, y, prediction, reference in rows:
        daily[day].append((prediction-y)**2 - (reference-y)**2)
    bs = mean((p-y)**2 for _,y,p,_ in rows)
    ref = mean((r-y)**2 for _,y,_,r in rows)
    print(name, "test", len(rows), "positive", sum(y for _,y,_,_ in rows),
          "model", bs, "reference", ref, "skill", 1-bs/ref,
          "difference", bs-ref, "interval", interval([mean(daily[d]) for d in sorted(daily)]))


def main():
    card = model()
    rainfall = archive()
    days = sorted(rainfall)
    months = defaultdict(list)
    predictions = []
    for i in range(7,len(days)):
        day = days[i]
        window = [rainfall[d] for d in days[i-7:i+1]]
        if any(x is None or not math.isfinite(x) for x in window):
            continue
        y = int(window[-1]>=10)
        if day < card["test_start"]:
            months[day[5:7]].append(y)
        else:
            p = probability(card,features(date.fromisoformat(day),window[:-1]))
            predictions.append((day,y,p,mean(months[day[5:7]])))
    report("Wet day",predictions)
    obs, _ = observations()
    train = [r[:4] for r in obs if r[0]<'2015']
    model_card = fit(train)
    months = defaultdict(list)
    for day,_,_,y in train:
        months[day[5:7]].append(y)
    refs = {m:mean(values) for m,values in months.items()}
    report("Landslide report",[(day,y,model_card["rates"][bucket(model_card,a,b)],refs[day[5:7]])
                               for day,a,b,y,_,_ in obs if day>='2015'])


if __name__ == "__main__":
    main()
