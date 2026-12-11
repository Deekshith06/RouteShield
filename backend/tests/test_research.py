import hashlib
import math
from unittest import TestCase
from ner.journey import compare_journeys,pilot_routes
from ner.weather import model,replay,research,WEATHER


class Research(TestCase):
    def test_artifacts(self):
        card=research()
        self.assertEqual(hashlib.sha256(WEATHER.read_bytes()).hexdigest(),card["sha256"])
        self.assertLess(card["train_end"],card["test_start"])
        self.assertEqual(card["experiment"]["corridor_days"],card["test_days"]*len(pilot_routes()))
        self.assertTrue(0<replay(model()["test_start"])<1)
        with self.assertRaises(ValueError):
            replay("2026-03-01")

    def test_weather_mixture(self):
        day="2024-06-10"
        route=dict(name="A",drive=30,weather=20,hold=10,chance=25,qualifies=False,closed=False,stop=0,toll=0)
        params=dict(crew=1,deadline=300,limit=420,rest=60,beta=0,routes=[route],weather_date=day)
        result=compare_journeys(params)["routes"][0]
        self.assertEqual(len(result["outcomes"]),4)
        self.assertAlmostEqual(sum(s["probability"] for s in result["outcomes"]),1)
        self.assertAlmostEqual(result["mean"],32.5+20*replay(day))

    def test_missing_coverage_never_becomes_zero_hazard(self):
        i,p=next((i,p) for i,p in enumerate(pilot_routes()) if min(r["coverage"] for r in p["routes"])<.99)
        routes=[dict(name=c["name"],drive=c["drive"],weather=0,hold=0,chance=0,qualifies=False,
                     closed=False,stop=0,toll=0) for c in p["routes"]]
        result=compare_journeys(dict(crew=1,deadline=30,limit=420,rest=60,beta=0,routes=routes,pilot_index=i,hazard_weight=50))
        for r,c in zip(result["routes"],p["routes"]):
            self.assertAlmostEqual(r["score"]-r["mean"],50*c["exposure_upper"])
