"""Reproduce the manuscript's five offline corridor and driver-scheduling cases.

Run from backend with python -m tools.paper_corridors. Coordinates use longitude
then latitude. The Shillong case uses the faculty walkthrough pins. The other
city pins use populated-place records from the bundled GeoNames index.
"""
import json
from time import perf_counter

from ner.journey import trip
from ner.regional_routes import regional_directions


CORRIDORS = [
    ("Guwahati-Shillong", (91.753940, 26.180598), (91.883000, 25.578000)),
    ("Gangtok-Guwahati", (88.61216, 27.32574), (91.74580, 26.18440)),
    ("Itanagar-Tezpur", (93.60987, 27.08694), (92.80000, 26.63333)),
    ("Kohima-Imphal", (94.11099, 25.67467), (93.94420, 24.80805)),
    ("Aizawl-Agartala", (92.71791, 23.72894), (91.27939, 23.83605)),
]


def summarize(route):
    drive = route["drive"]
    inputs = {"drive": drive, "stop": 0, "toll": 0, "weather": 0}
    return {
        "km": route["km"],
        "moving_min": drive,
        "one_driver_min": trip(inputs, 1, 420, 60, False)["elapsed"],
        "two_driver_min": trip(inputs, 2, 420, 60, False)["elapsed"],
    }


def main():
    for name, origin, destination in CORRIDORS:
        start = perf_counter()
        result = regional_directions(origin, destination)
        seconds = perf_counter() - start
        if result is None:
            raise ValueError(f"Bundled regional graph required for {name}")
        candidates = [summarize(route) for route in result["routes"]]
        record = dict(corridor=name, origin=origin, destination=destination,
                      snap_metres=[pin["metres"] for pin in result["snapped"]],
                      candidates=candidates, graph_call_seconds=round(seconds, 3))
        if len(candidates) == 2:
            for crew in ("one_driver", "two_driver"):
                elapsed = sorted(c[crew + "_min"] for c in candidates)
                record[crew + "_tie_hold_min"] = elapsed[1] - elapsed[0]
        print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
