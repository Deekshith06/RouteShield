"""Directed Shillong routing, shared by the research build and request-time planner."""
import heapq
import json
import math
import gzip
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

WEST, EAST, SOUTH, NORTH = 91.855, 91.925, 25.552, 25.601
SPEED = {"trunk": 35, "primary": 30, "secondary": 25, "tertiary": 22,
         "unclassified": 18, "residential": 15}


def project(point):
    lon, lat = point
    return (round((lon-WEST)/(EAST-WEST)*840, 1), round((NORTH-lat)/(EAST-WEST)*840/.902, 1))


def svg_path(points):
    return "M" + " ".join(f"{x:g},{y:g}" for x, y in map(project, points))


def path(graph, start, end, penalized):
    queue, best, previous = [(0, start)], {start: 0}, {}
    while queue:
        cost, node = heapq.heappop(queue)
        if cost != best[node]:
            continue
        if node == end:
            route = []
            while node != start:
                parent, km, mins = previous[node]
                route.append((parent, node, km, mins))
                node = parent
            return route[::-1]
        for target, km, mins in graph[node]:
            new = cost + mins * (5 if (node, target) in penalized else 1)
            if new < best.get(target, math.inf):
                best[target] = new
                previous[target] = node, km, mins
                heapq.heappush(queue, (new, target))
    raise ValueError("No connected candidate")



def network(data):
    coords = {e["id"]: (e["lon"], e["lat"]) for e in data["elements"] if e["type"] == "node"}
    roads, graph, named = defaultdict(list), defaultdict(list), defaultdict(set)
    for e in data["elements"]:
        tags = e.get("tags", {})
        kind = tags.get("highway")
        if e["type"] != "way" or kind not in SPEED or any(tags.get(k) in ("no","private") for k in ("motor_vehicle","access","hgv")):
            continue
        ids = e["nodes"]
        coords_in = [coords[n] for n in ids if n in coords]
        if len(coords_in) != len(ids) or not all(WEST <= lon <= EAST and SOUTH <= lat <= NORTH for lon,lat in coords_in):
            continue
        roads["major" if kind in ("trunk","primary","secondary") else "local"].append(svg_path(coords_in))
        if tags.get("name"):
            named[tags["name"]].update(ids)
        oneway = tags.get("oneway", "yes" if tags.get("junction") == "roundabout" else "no")
        for a,b in zip(ids,ids[1:]):
            lon,lat = coords[a]
            x,y = coords[b]
            km = math.hypot((x-lon)*100.35,(y-lat)*111.2)
            mins = 60*km/SPEED[kind]
            if oneway != "-1":
                graph[a].append((b,km,mins))
            if oneway not in ("yes","1","true"):
                graph[b].append((a,km,mins))
    return coords, graph, named, roads


def summarize(coords, edges, hazard, name):
    tr=hazard["transform"]
    a=edges[0][0]
    points = [coords[a]] + [coords[v] for _,v,_,_ in edges]
    scored=exposure=0.
    for u,v,km,_ in edges:
        lon,lat=((p+q)/2 for p,q in zip(coords[u],coords[v]))
        col,row=math.floor((lon-tr[3])/tr[0]),math.floor((lat-tr[7])/tr[5])
        score=hazard["cells"].get(f"{row},{col}")
        if score is not None:
            scored+=km
            exposure+=km*score
    length=sum(e[2] for e in edges)
    return dict(name=name, d=svg_path(points),
                           exposure=exposure, exposure_upper=exposure+max(0,length-scored), coverage=scored/length,
                           km=round(sum(e[2] for e in edges),2),
                           drive=max(1,round(sum(e[3] for e in edges))))


ROOT=Path(__file__).parent

@lru_cache(maxsize=1)
def loaded():
    raw=json.loads(gzip.decompress((ROOT/"shillong_roads.json.gz").read_bytes()))
    coords, graph, named, _ = network(raw)
    nodes={v for u in graph for v,_,_ in graph[u]} | set(graph)
    anchors={}
    for name, ids in named.items():
        lon=sum(coords[n][0] for n in ids)/len(ids)
        lat=sum(coords[n][1] for n in ids)/len(ids)
        anchors[name]=min(ids,key=lambda n:(math.dist(coords[n],(lon,lat)),n))
    for feature in raw["elements"]:
        tags=feature.get("tags",{})
        if not tags.get("name") or tags.get("amenity")!="hospital":
            continue
        points=([coords[feature["id"]]] if feature["type"]=="node" else
                [coords[n] for n in feature.get("nodes",[]) if n in coords])
        if not points:
            continue
        lon,lat=map(lambda seq:sum(seq)/len(seq),zip(*points))
        if WEST<=lon<=EAST and SOUTH<=lat<=NORTH:
            def km(n):
                x,y=coords[n]
                return math.hypot((lon-x)*100.35,(lat-y)*111.2)
            nearest=min(nodes,key=lambda n:(km(n),n))
            if km(nearest)<=.35:
                anchors.setdefault(tags["name"],nearest)
    return {n:coords[n] for n in nodes},graph,anchors,json.loads((ROOT/"lhasa_clip.json").read_bytes())


def resolve(text):
    coords,_,names,_=loaded()
    if not isinstance(text,str) or len(text)>140:
        raise ValueError("Enter a mapped road or latitude, longitude.")
    for name,node in names.items():
        if name.casefold()==text.strip().casefold():
            return node,name
    try:
        lat,lon=map(float,text.split(","))
    except ValueError:
        raise ValueError("Unknown place. Choose a suggested road or enter latitude, longitude.") from None
    if not WEST<=lon<=EAST or not SOUTH<=lat<=NORTH:
        raise ValueError("This point is outside the Shillong map.")
    def distance(n):
        x,y=coords[n]
        return math.hypot((x-lon)*100.35,(y-lat)*111.2)
    node=min(coords,key=distance)
    if distance(node)>.35:
        raise ValueError("No routable road within 350 m of that point.")
    return node,f"{lat:.5f}, {lon:.5f}"


@lru_cache(maxsize=64)
def between(a,b):
    coords,graph,_,hazard=loaded()
    if a==b:
        raise ValueError("Both endpoints snap to the same road node. Move one pin.")
    try:
        first=path(graph,a,b,set())
        second=path(graph,a,b,{(u,v) for u,v,_,_ in first})
    except ValueError:
        raise ValueError("No directed road path connects those locations in this extract.") from None
    paths=[first] if first==second else [first,second]
    return [summarize(coords,edges,hazard,name) for edges,name in zip(paths,("Route A","Route B"))]


def directions(payload):
    if not isinstance(payload,dict):
        raise ValueError("Supply origin and destination.")
    a,origin=resolve(payload.get("origin"))
    b,destination=resolve(payload.get("destination"))
    coords=loaded()[0]
    return dict(origin=origin,destination=destination,query={k:payload[k] for k in ("origin","destination")},
                start=project(coords[a]),end=project(coords[b]),routes=between(a,b))


@lru_cache(maxsize=1)
def base_map():
    snapshot=json.loads((ROOT/"dispatch_pilot.json").read_bytes())
    coords,_,places,_=loaded()
    return dict(snapshot=snapshot["snapshot"],roads=snapshot["roads"],
                labels=[dict(name=name,xy=project(coords[node])) for name,node in sorted(places.items())])

