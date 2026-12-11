from unittest import TestCase
from ner.road_network import directions, loaded, resolve, path
from ner.journey import compare_journeys
from ner.weather import replay,forecast


class DirectionsTest(TestCase):
    def test_final_fit_responds_to_recent_rain(self):
        dry=forecast("2026-06-01",[0]*7)
        wet=forecast("2026-06-01",[25]*7)
        self.assertLess(dry,wet)
        with self.assertRaises(ValueError):
            forecast("2026-06-01",[1,2])
    def test_unseen_pair(self):
        trip=directions({"origin":"Jail Road","destination":"Sacred Heart Road"})
        self.assertGreater(trip["routes"][0]["km"],0)
        routes=[dict(name=r["name"],drive=r["drive"],closed=False,qualifies=False,chance=0,
                     hold=0,toll=0,weather=20,stop=0) for r in trip["routes"]]
        out=compare_journeys(dict(endpoints=trip["query"],routes=routes,weather_date="archive-next-day",
                                  deadline=60,limit=420,rest=60,beta=0,crew=1,hazard_weight=30))
        self.assertTrue(out["recommended"])
        self.assertAlmostEqual(out["rain_probability"],replay("archive-next-day"))
        routes[0]["drive"]+=10
        with self.assertRaises(ValueError):
            compare_journeys(dict(endpoints=trip["query"],routes=routes,deadline=60,limit=420,rest=60,beta=0,crew=1))

    def test_coordinates_and_bad_inputs(self):
        coords,_,_,_=loaded()
        node,_=resolve("gs road")
        x,y=coords[node]
        self.assertEqual(resolve(f"{y}, {x}")[0],node)
        for t in ("Mumbai","0,0","nan,inf","",None):
            with self.subTest(t=t),self.assertRaises(ValueError):
                resolve(t)
        with self.assertRaisesRegex(ValueError,"same"):
            directions(dict(origin="GS Road",destination=f"{y}, {x}"))

    def test_directed_graph(self):
        from collections import defaultdict
        graph=defaultdict(list,{1:[(2,.1,.2)],2:[(3,.1,.2)]})
        self.assertEqual(len(path(graph,1,3,set())),2)
        with self.assertRaises(ValueError):
            path(graph,3,1,set())
