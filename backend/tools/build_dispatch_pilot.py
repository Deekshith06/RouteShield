"""Rebuild the twelve fixed benchmark trips with the interactive routing engine."""
import argparse
import gzip
import json
import math
from pathlib import Path
import sys

if __package__ in (None,""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ner.road_network import network, path, project, summarize


def build(data,hazard):
    coords,graph,named,roads=network(data)
    def anchor(street, lon, lat):
        return min(named[street], key=lambda n: (math.dist(coords[n],(lon,lat)),n))
    pilots = []
    hubs=[("GS Road",91.882,25.578),("Laitumkhrah Main Road",91.907,25.574),
          ("MG road",91.881,25.576),("New Polo Road",91.891,25.587)]
    pairs=[(0,1),(2,3)]+[(a,b) for a in range(4) for b in range(4) if a!=b and (a,b) not in [(0,1),(2,3)]]
    for origin,dest in pairs:
        start_street,start_lon,start_lat=hubs[origin]
        end_street,end_lon,end_lat=hubs[dest]
        a,b = anchor(start_street,start_lon,start_lat),anchor(end_street,end_lon,end_lat)
        first = path(graph,a,b,set())
        second = path(graph,a,b,{(u,v) for u,v,_,_ in first})
        if first == second:
            raise ValueError("Expected distinct pilot paths")
        candidates=[summarize(coords,edges,hazard,name) for edges,name in zip((first,second),("Route A","Route B"))]
        pilots.append(dict(origin=start_street,destination=end_street,start=project(coords[a]),
                           end=project(coords[b]),routes=candidates))
    return dict(snapshot=data["osm3s"]["timestamp_osm_base"],hazard_date=hazard["date"],roads={k:"".join(v) for k,v in roads.items()},pilots=pilots)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw=args.input.read_bytes()
    if args.input.suffix==".gz":
        raw=gzip.decompress(raw)
    hazard=json.loads((Path(__file__).resolve().parents[1]/"ner"/"lhasa_clip.json").read_bytes())
    result = build(json.loads(raw),hazard)
    args.output.write_text(json.dumps(result,separators=(",",":")), encoding="utf-8")
