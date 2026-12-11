"""Check the offline faculty demo with only standard Python and the bundled data."""
import json
import re
from threading import Thread
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from ner.planner_server import Handler, wide_map


def main():
    wide_map.Service.offline_demo = True
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"

            def get(path, payload=None):
                request = Request(base + path, data=None if payload is None else json.dumps(payload).encode(),
                                  headers={"Content-Type": "application/json"})
                with urlopen(request, timeout=45) as response:
                    return response.read()

            def data(path, payload=None):
                return json.loads(get(path, payload))

            for page in ("/map", "/dispatch", "/project"):
                html = get(page).decode()
                assert 'name="routeshield-demo" content="offline"' in html, page
                assets = re.findall(r'(?:src|href)="(/assets/[^"<>]+)"', html)
                assert any(asset.endswith(".js") for asset in assets), page
                assert all(get(asset) for asset in assets), page
            assert json.loads(get("/assets/regional-highways.geojson"))["features"]
            for city in ("Guwahati", "Shillong"):
                found = data("/api/v1/map/places", {"q": city})
                assert any(match["source"] == "GeoNames" and match["label"].startswith(city + ",")
                           for match in found["matches"]), city
            trip = {"from": [91.75394, 26.180598], "to": [91.883, 25.578]}
            results = data("/api/v1/map/routes", trip)
            assert results["engine"] == "regional"
            routes = results["routes"]
            assert len(routes) >= 2 and all(route["conditions"]["mappedRoads"] is None for route in routes)
            print("Regional route options (km, modeled driving minutes):", [(r["km"], r["drive"]) for r in routes])
            closure = 977963755
            assert closure in routes[0]["wayIds"]
            detour = data("/api/v1/map/routes", {**trip, "avoidWays": [closure]})["routes"]
            assert detour and all(closure not in r["wayIds"] and r["km"] > routes[0]["km"] for r in detour)
            print("Closure scenario detours (km, modeled driving minutes):", [(r["km"], r["drive"]) for r in detour])

            def candidate(i, r):
                return {"name": f"Route {i+1}", "drive": r["drive"], "weather": 0, "toll": 0, "stop": 0,
                        "chance": 0, "hold": 0, "qualifies": False, "closed": False}

            options = [candidate(i, route) for i, route in enumerate(routes)]
            plan = {"routes": options, "limit": 420, "rest": 60, "deadline": 600, "beta": 1, "crew": 1}
            assert data("/api/v1/journeys/compare", plan)["recommended"] == ["Route 1"]
            options[0].update(chance=100, hold=60)
            assert data("/api/v1/journeys/compare", plan)["recommended"] == ["Route 2"]
            pilot = data("/api/v1/dispatch/pilot")
            assert len(pilot["pilots"]) == 12
            research = data("/api/v1/research")
            assert research["test_days"] == 1096 and research["brier"] < research["baseline_brier"]
            assert research["landslide"]["test"] == 8772 and research["landslide"]["test_reports"] == 23
            print("PASS: packaged map, research pages and assets; GeoNames, route, detour, assumed hold, pilot and research APIs.")
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
