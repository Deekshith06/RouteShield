"""Retrospective baseline/alert capacity check for the locked 2015–2016 cells.

Run with Python 3.10+:
  python landslide_stress.py --backend /path/to/RouteShield/backend

No external packages or network data; evaluation only, writes nothing.
"""
import argparse
from collections import defaultdict
from hashlib import sha256
from itertools import groupby
import json
import math
from pathlib import Path
from statistics import mean
import sys


def capture_at_budget(pairs, fraction):
    """Expected counts over uniformly random tie-breaks at the budget cutoff."""
    budget = math.floor(fraction * len(pairs))
    remaining = budget
    captured = 0.0
    for _, group in groupby(sorted(pairs, key=lambda row: row[1], reverse=True),
                            key=lambda row: row[1]):
        tied = list(group)
        included = min(remaining, len(tied))
        captured += sum(y for y, _ in tied) * included / len(tied)
        remaining -= included
        if not remaining:
            break
    positives = sum(y for y, _ in pairs)
    return dict(review_cell_days=budget, expected_reports_captured=captured,
                recall=captured / positives, precision=captured / budget)


def run(backend):
    sys.path.insert(0, str(backend.resolve()))
    from ner.landslide import OBS, bucket, fit, observations
    from tools.paper_diagnostics import metrics
    from tools.paper_scores import interval

    rows, sites = observations()
    train = [r for r in rows if r[0] < "2015-01-01"]
    test = [r for r in rows if r[0] >= "2015-01-01"]
    assert train and test and max(r[0] for r in train) < min(r[0] for r in test)
    card = fit([r[:4] for r in train])
    month_labels, local_month_labels = defaultdict(list), defaultdict(list)
    for day, _, _, y, lat, lon in train:
        month = day[5:7]
        month_labels[month].append(y)
        local_month_labels[lat, lon, month].append(y)
    global_month = {m: mean(labels) for m, labels in month_labels.items()}
    # Same fixed 50-cell-day prior weight as current rain-bin model. Do not tune on test.
    prior_weight = 50
    pred = defaultdict(list)
    differences = defaultdict(list)
    for day, rain_before, older_rain, y, lat, lon in test:
        month = day[5:7]
        pooled = global_month[month]
        labels = local_month_labels[lat, lon, month]
        local = (sum(labels) + prior_weight * pooled) / (len(labels) + prior_weight)
        rain_only = card["rates"][bucket(card, rain_before, older_rain)]
        for name, value in (("rain_bins", rain_only), ("pooled_month", pooled), ("cell_month", local)):
            pred[name].append((y, value))
        differences[day].append((y - rain_only) ** 2 - (y - local) ** 2)

    scores = {name: dict(metrics(pairs),
                         alert_budget_5pct=capture_at_budget(pairs, .05))
              for name, pairs in pred.items()}
    by_cell = defaultdict(int)
    by_year = defaultdict(int)
    for day, _, _, y, lat, lon in test:
        by_cell[lat, lon] += y
        by_year[day[:4]] += y
    return dict(
        train_cell_days=len(train), test_cell_days=len(test),
        train_reports=sum(r[3] for r in train), test_reports=sum(r[3] for r in test),
        test_reports_by_year=dict(sorted(by_year.items())),
        cells=len(sites), cells_with_test_reports=sum(y > 0 for y in by_cell.values()),
        timezone_note="Calendar-dated labels; this exercise does not verify live issuance or reporting lag.",
        budget_note="Top floor(0.05 × test cell-days) within the retrospective test window. Ties averaged. Not a live operating threshold or evaluation of true landslide incidence.",
        scores=scores,
        rain_minus_local_brier=mean(mean(differences[d]) for d in sorted(differences)),
        rain_minus_local_brier_block95=interval([mean(differences[d]) for d in sorted(differences)]),
        input_sha256={p.name: sha256(p.read_bytes()).hexdigest()
                      for p in (OBS / "nasa_landslides.csv", OBS / "era5_landslide_sites.json.gz")},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, required=True)
    print(json.dumps(run(parser.parse_args().backend), indent=2))
