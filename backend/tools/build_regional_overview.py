"""Build a lightweight local basemap from the highways in the regional road inputs."""
import argparse
import json
import math
from pathlib import Path

import osmium


def simplify(points, tolerance=.00045):
    keep = {0, len(points)-1}
    stack = [(0, len(points)-1)]
    while stack:
        start, end = stack.pop()
        ax, ay = points[start]
        bx, by = points[end]
        dx, dy = bx-ax, by-ay
        length = dx*dx + dy*dy
        best, index = tolerance, None
        for i in range(start+1, end):
            x, y = points[i]
            f = max(0, min(1, ((x-ax)*dx+(y-ay)*dy)/length)) if length else 0
            distance = math.hypot(x-ax-f*dx, y-ay-f*dy)
            if distance > best:
                best, index = distance, i
        if index is not None:
            keep.add(index)
            stack.extend(((start, index), (index, end)))
    return [[round(v, 5) for v in points[i]] for i in sorted(keep)]


def build(inputs, output):
    seen = set()
    groups = {"primary": [], "trunk": [], "motorway": []}
    for source in inputs:
        ways = (osmium.FileProcessor(str(source)).with_locations()
                .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
                .with_filter(osmium.filter.KeyFilter("highway")))
        for way in ways:
            kind = way.tags.get("highway")
            if kind not in groups or way.id in seen or len(way.nodes)<2:
                continue
            if all(n.location.valid() for n in way.nodes):
                groups[kind].append(simplify([(n.lon,n.lat) for n in way.nodes]))
                seen.add(way.id)
    features = [dict(type="Feature", properties=dict(road=k),
                geometry=dict(type="MultiLineString", coordinates=v)) for k,v in groups.items() if v]
    output.write_text(json.dumps(dict(type="FeatureCollection",features=features),separators=(",",":")))
    print(f"Prepared {len(seen):,} highway ways in {output.stat().st_size:,} bytes")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs",nargs="+",type=Path)
    p.add_argument("--output",required=True,type=Path)
    args=p.parse_args()
    build(args.inputs,args.output)
