"""Paired retrospective route decisions. Actual rain class, assumed inspection process."""
import json
from ner.journey import compare_journeys, pilot_routes
from ner.weather import archive, model, ROOT


def replay_config(pilot):
    routes=[dict(name=c["name"], drive=c["drive"], weather=15 if i==0 else 0, toll=0,stop=0,
                 hold=120 if i==1 else 0,chance=5 if i==1 else 0,qualifies=False,closed=False)
            for i,c in enumerate(pilot["routes"])]
    return dict(routes=routes,crew=1,limit=420,rest=60,deadline=30,beta=1)


def evaluate():
    card=model()
    totals={}
    days=[day for day in archive() if card["test_start"]<=day<=card["test_end"] and archive()[day] is not None]
    missing_pairs=0
    for pilot in pilot_routes():
        config=replay_config(pilot)
        routes=config["routes"]
        def chosen(output):
            return next(i for i,r in enumerate(output["routes"]) if r["name"] in output["recommended"])
        dry=compare_journeys(dict(config,routes=[dict(r,weather=0) for r in routes]))
        wet=compare_journeys(config)
        fastest=min(range(2),key=lambda i:routes[i]["drive"])
        complete=all(c["coverage"]>=.999999 for c in pilot["routes"])
        missing_pairs+=int(not complete)
        least=min(range(2),key=lambda i:pilot["routes"][i]["exposure_upper"])
        deterministic=chosen(compare_journeys(dict(config,routes=[dict(r,hold=round(r["hold"]*r["chance"]/100),chance=100) for r in routes])))
        for day in days:
            actual=wet if archive()[day]>=10 else dry
            choices={"Nominal fastest":fastest,"Least exposure (upper bound)":least,"Fixed mean holds":deterministic,"Fixed weather hold":chosen(wet),
                     "Rainfall replay":chosen(compare_journeys(dict(config,weather_date=day)))}
            for method,i in choices.items():
                total=totals.setdefault(method,[0.,0.,0.])
                observed=actual["routes"][i]
                for j,k in enumerate(("mean","late","on_time")):
                    total[j]+=observed[k]
    count=len(days)*len(pilot_routes())
    return dict(corridor_days=count,exposure_fallback_corridors=missing_pairs, methods={m:dict(zip(("elapsed","late","on_time"),[v/count for v in vals])) for m,vals in totals.items()})


if __name__=="__main__":
    result=evaluate()
    (ROOT/"route_experiment.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(result)
