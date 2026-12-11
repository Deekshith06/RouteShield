"""Run from backend with python -m tools.paper_diagnostics; results are JSON on stdout."""
from collections import defaultdict
from itertools import groupby
import json
from math import isclose
from statistics import mean

from ner.landslide import bucket, fit, observations
from ner.journey import compare_journeys, pilot_routes
from ner.weather import WEATHER, model, probability
from tools.evaluate_routes import replay_config
from tools.paper_scores import interval
from tools.train_rain import fit_logistic, samples_from_archive


def metrics(pairs):
    """Threshold-averaged precision, pooling all observations with equal scores."""
    total_positive = sum(y for y, _ in pairs)
    true_positive = 0
    selected = 0
    ap = 0.0
    ranked = sorted(pairs, key=lambda pair: pair[1], reverse=True)
    for _, tied in groupby(ranked, key=lambda pair: pair[1]):
        labels = [y for y, _ in tied]
        added = sum(labels)
        true_positive += added
        selected += len(labels)
        ap += added * true_positive / selected
    return dict(n=len(pairs), positive=total_positive, prevalence=total_positive/len(pairs),
                brier=mean((p-y)**2 for y, p in pairs),
                average_precision=ap/total_positive if total_positive else None)


def seasonal_reference(month_labels):
    months = defaultdict(list)
    for month, label in month_labels:
        months[month].append(label)
    return {month: mean(labels) for month, labels in months.items()}


def annual_scores(rows):
    years = sorted({year for year, *_ in rows})
    output = {}
    for year in [*years, 'pooled']:
        subset = [r for r in rows if year == 'pooled' or year == r[0]]
        output[year] = dict(model=metrics([(y, p) for _, y, p, _ in subset]),
                            monthly=metrics([(y, ref) for _, y, _, ref in subset]))
    return output


def rainfall_diagnostics():
    card = model()
    samples = samples_from_archive(json.loads(WEATHER.read_bytes()))
    train = [r for r in samples if r[0].isoformat() < card['test_start']]
    test = [r for r in samples if r[0].isoformat() >= card['test_start']]
    monthly = seasonal_reference((d.month, y) for d, _, y in train)
    rows = [(d.year, y, probability(card, x), monthly[d.month]) for d, x, y in test]
    calibration = []
    for i in range(5):
        lower, upper = i/5, (i+1)/5
        subset = [(y, p) for _, y, p, _ in rows if lower <= p and (p < upper or i == 4)]
        if subset:
            calibration.append(dict(lower=lower, upper=upper, n=len(subset),
                                    observed=mean(y for y, _ in subset), predicted=mean(p for _, p in subset)))
    ablations = {}
    for name, columns in [('season_only', slice(0, 2)), ('rain_lags_only', slice(2, 5)),
                          ('prior_day_only', slice(2, 3))]:
        subset_card = fit_logistic([(d, x[columns], y) for d, x, y in train])
        ablations[name] = metrics([(y, probability(subset_card, x[columns])) for _, x, y in test])
    return dict(scores=annual_scores(rows), calibration=calibration, ablations=ablations,
                dispatch=dispatch_diagnostics(rows))


def dispatch_diagnostics(rows):
    """Use identical wet/dry branches and evaluate every policy on the observed class."""
    metrics_by_policy = defaultdict(lambda: defaultdict(list))
    daily_score_deltas = defaultdict(list)
    switches = 0
    for pilot in pilot_routes():
        config = replay_config(pilot)
        dry = compare_journeys(dict(config, routes=[dict(r, weather=0) for r in config['routes']]))['routes']
        wet = compare_journeys(config)['routes']
        for i, (_, y, prediction, reference) in enumerate(rows):
            actual = wet if y else dry
            choices = {}
            for policy, p in [('full', prediction), ('monthly', reference), ('perfect_weather', y)]:
                scores = [p*w['score'] + (1-p)*d['score'] for w, d in zip(wet, dry)]
                choice = next(j for j, score in enumerate(scores) if isclose(score, min(scores)))
                choices[policy] = choice
                for key in ('mean', 'late', 'on_time', 'score'):
                    metrics_by_policy[policy][key].append(actual[choice][key])
            switches += int(choices['full'] != choices['monthly'])
            daily_score_deltas[i].append(actual[choices['full']]['score'] - actual[choices['monthly']]['score'])
    daily = [mean(values) for _, values in sorted(daily_score_deltas.items())]
    return dict(outcomes={policy:{k:mean(values) for k,values in stats.items()}
                          for policy,stats in metrics_by_policy.items()},
                different_corridor_days=switches, score_difference=mean(daily),
                score_difference_block_interval=interval(daily))


def landslide_predictions(train, test):
    card = fit([r[:4] for r in train])
    monthly = seasonal_reference((day[5:7], y) for day, _, _, y, _, _ in train)
    return [(day[:4], y, card['rates'][bucket(card, recent, older)], monthly[day[5:7]])
            for day, recent, older, y, _, _ in test]


def landslide_diagnostics():
    rows, _ = observations()
    early = [r for r in rows if r[0] < '2015']
    late = [r for r in rows if r[0] >= '2015']
    predictions = landslide_predictions(early, late)
    transfer = []
    cells = sorted({r[4:] for r in early})
    for cell in cells:
        transfer.extend(landslide_predictions([r for r in early if r[4:] != cell],
                                              [r for r in late if r[4:] == cell]))
    return dict(scores=annual_scores(predictions), spatial_folds=len(cells),
                held_out_cell_and_time=annual_scores(transfer)['pooled'])


if __name__ == '__main__':
    print(json.dumps(dict(rain=rainfall_diagnostics(), landslide=landslide_diagnostics()), indent=2))
