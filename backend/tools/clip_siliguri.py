"""Extract complete highway ways and linked turn restrictions for the Sikkim connector.

Usage: uv run --with osmium python -m tools.clip_siliguri EAST.osm.pbf CONNECTOR.osm.pbf
"""
import argparse
from pathlib import Path

import osmium


def clip(source, output):
    # Include Sevoke, Siliguri and the northern West Bengal approaches to Assam.
    west, south, east, north = 87.95, 26.20, 90.05, 27.38
    roads = set()
    ways = (osmium.FileProcessor(str(source)).with_locations()
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter("highway")))
    with osmium.BackReferenceWriter(str(output), str(source), remove_tags=False) as writer:
        for way in ways:
            if any(n.location.valid() and west <= n.lon <= east and south <= n.lat <= north
                   for n in way.nodes):
                roads.add(way.id)
                writer.add(way)
        relations = osmium.FileProcessor(str(source), osmium.osm.RELATION)
        for rel in relations:
            if rel.tags.get("type") == "restriction" and any(
                m.type == "w" and m.ref in roads for m in rel.members
            ):
                writer.add(rel)
    print(f"Wrote {len(roads):,} highway ways to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    clip(args.source, args.output)
