"""Evaluate one route's inspection probability using the same simulator as the planner."""
import argparse
import csv
import json
import sys
from pathlib import Path

from ner.journey import compare_journeys


def sweep(inputs, name):
    compare_journeys(inputs)
    if name not in {route["name"].strip() for route in inputs["routes"]}:
        raise ValueError("Choose a route name from the exported scenario.")
    for crew in (1, 2):
        for chance in range(101):
            routes = [dict(route, chance=chance) if route["name"].strip() == name else route
                      for route in inputs["routes"]]
            result = compare_journeys(dict(inputs, crew=crew, routes=routes))
            if not result["recommended"]:
                yield crew, name, chance, "all closed", "", "", ""
            for row in result["routes"]:
                if row["name"] in result["recommended"]:
                    yield (crew, name, chance, "selected", row["name"],
                           round(row["mean"], 3), round(row["late"], 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("route")
    args = parser.parse_args()
    try:
        payload = json.loads(args.export.read_text(encoding="utf-8-sig"))
        rows = list(sweep(payload["inputs"], args.route))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Scenario error: {error}\n")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("drivers", "varied_route", "inspection_pct", "status", "recommended",
                     "mean_elapsed_min", "mean_late_min"))
    writer.writerows(rows)
