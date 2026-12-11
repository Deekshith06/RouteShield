import json
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread

from ner.journey import compare_journeys
from ner.planner_server import ENDPOINT, Handler


def route(name="A", **overrides):
    return {"name": name, "drive": 480, "weather": 0, "toll": 0, "stop": 0,
            "chance": 0, "hold": 0, "qualifies": False, "closed": False, **overrides}


def plan(*routes, **settings):
    return dict({"routes": list(routes), "limit": 420, "rest": 60,
                 "deadline": 600, "beta": 1, "crew": 1}, **settings)


class Journeys(unittest.TestCase):
    def test_deadline_and_inspection_change_choice(self):
        a = route(weather=480)
        b = route("B", drive=540, chance=20, hold=4320)
        result = compare_journeys(plan(a, b, deadline=1080))
        self.assertEqual(result["recommended"], ["A"])
        self.assertAlmostEqual(result["routes"][1]["on_time"], .8)
        b["chance"] = 1
        self.assertEqual(compare_journeys(plan(a, b, deadline=1080))["recommended"], ["B"])

    def test_no_duplicate_rest(self):
        for qualifying, expected in [(True, 840), (False, 900)]:
            out = compare_journeys(plan(route(hold=360, chance=100, qualifies=qualifying)))
            self.assertEqual(out["routes"][0]["mean"], expected)

    def test_two_drivers_share_clock(self):
        out = compare_journeys(plan(route(drive=900), crew=2))
        events = out["routes"][0]["outcomes"][0]["timeline"]
        self.assertEqual(sum(s["end"] - s["start"] for s in events), 900)
        self.assertEqual({s["driver"] for s in events}, {1, 2})

    def test_two_drivers_need_stationary_rest_when_passenger_time_short(self):
        out = compare_journeys(plan(route(drive=130), crew=2, limit=60, rest=90))
        self.assertEqual(out["routes"][0]["mean"], 160)

    def test_duration_at_limit_needs_no_final_break(self):
        out = compare_journeys(plan(route(drive=420), deadline=420))
        self.assertEqual(out["routes"][0]["on_time"], 1)

    def test_closed_and_ties(self):
        self.assertEqual(compare_journeys(plan(route(closed=True)))["recommended"], [])
        self.assertEqual(compare_journeys(plan(route(), route("B")))["recommended"], ["A", "B"])

    def test_tail_and_deadline_units(self):
        for chance, expected in [(10, 60), (11, 160)]:
            r = compare_journeys(plan(route(drive=60, hold=100, chance=chance), deadline=60))["routes"][0]
            self.assertEqual(r["p90"], expected)
            self.assertAlmostEqual(r["late"], chance)
            self.assertAlmostEqual(r["score"], 60 + 2 * chance)

    def test_reject_invalid_inputs(self):
        for payload in [None, plan(), plan(route(), route()), plan(route(chance=float("nan"))),
                        plan(route(closed="false")), plan(route(), crew=True), plan(route(drive=0))]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                compare_journeys(payload)

    def test_local_http_ui_and_validation(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                conn.request("GET", "/api/v1/dispatch/pilot")
                snapshot = json.loads(conn.getresponse().read())
                self.assertTrue(snapshot["roads"]["major"].startswith("M"))
                for pilot in snapshot["pilots"]:
                    candidates = pilot["routes"]
                    self.assertEqual(len(candidates), 2)
                    self.assertNotEqual(candidates[0]["d"], candidates[1]["d"])
                    payload = plan(*(route(c["name"], drive=c["drive"]) for c in candidates))
                    self.assertTrue(compare_journeys(payload)["recommended"])
                for path in ["/planner/", "/planner/app.js", "/planner/style.css"]:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertTrue(response.read())
                for payload, code in [(plan(route()), 200), (plan(route(drive=-1)), 422)]:
                    conn.request("POST", ENDPOINT, json.dumps(payload))
                    response = conn.getresponse()
                    self.assertEqual(response.status, code)
                    self.assertIsInstance(json.loads(response.read()), dict)
                conn.close()
            finally:
                server.shutdown()
                thread.join()
