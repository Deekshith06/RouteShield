"""Offline Northeast freight planning on a dated OpenStreetMap road snapshot."""
from decimal import Decimal
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
from heapq import heappop, heappush
from itertools import islice
import json
import math
from pathlib import Path
import sqlite3
import struct

from .corridor import freight_minutes

DATABASE = Path(__file__).with_name("ner_roads.sqlite")
COORD = struct.Struct("<ii")
MAX_SNAP_M = 1000
PROFILE = "RouteShield regional freight"
# The original prebuilt database predates per-input dates. Match the exact PBF
# digest recorded in its meta table to the replication timestamp in its header.
LEGACY_SNAPSHOT_DATES = {
    "7dd770596ff40f3a8ebd876255ebd782e60daad4b37d8e725798bd264d7db7ce": "2026-11-27T21:21:21Z",
}
# Directly audited from the two exact input files, not from field inspection.
# maxheight=below_default indicates a low clearance without a numeric reading.
# The snapshot tagged way 1051745188 and eight crossing nodes. Legacy SQLite
# does not keep original internal node IDs, so mark the entire adjacent ways.
LOW_HEIGHT_SOURCES = frozenset((*LEGACY_SNAPSHOT_DATES,
                                "ba574b9bf2429c3c4e32d95d8aabc47b0fdedf80dfcc474016187b75826c1450"))
LOW_HEIGHT_WAYS = frozenset({1051745188, 1196760857, 851590116, 815753464,
                            920075569, 1339761097, 1306382150})


def low_height_way_ids(sources):
    return LOW_HEIGHT_WAYS if frozenset(p.get("sha256") for p in sources) == LOW_HEIGHT_SOURCES else frozenset()


LIMITS = ("Offline OSM tags are not current clearance. Verify signs, closures, permits and seasonal restrictions locally. "
          "Missing dimensions and unsupported rules are unknown. Freight speeds are planning assumptions.")


def inside_ring(point, ring):
    x,y = point
    return sum((a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]
               for a,b in zip(ring,ring[1:])) % 2 == 1


def covered(point, meta):
    x,y = point
    if any(w<=x<=e and s<=y<=n for w,s,e,n in meta["additionalBounds"]):
        return True
    return any(inside_ring(point, polygon[0]) and not any(inside_ring(point, h) for h in polygon[1:])
               for polygon in meta["footprint"]["coordinates"])


def snap(db, point):
    x,y = point
    tx,ty = math.floor(x*100),math.floor(y*100)
    tiles = [i*10000+j for i in range(tx-2,tx+3) for j in range(ty-2,ty+3)]
    rows = db.execute("SELECT id,x,y,component FROM node WHERE tile IN ("+",".join("?"*len(tiles))+")", tiles)
    scale = math.cos(math.radians(y))
    nearest = None
    for n,lon,lat,component in rows:
        xy = [lon/1e6,lat/1e6]
        distance = 111200*math.hypot((xy[0]-x)*scale,xy[1]-y)
        if distance<=MAX_SNAP_M and (nearest is None or distance<nearest[0]):
            nearest = (distance,n,xy,component)
    if nearest is None:
        raise ValueError("No mapped regional freight-road junction within 1 km of a pin. Move it to a road entrance.")
    return nearest


EDGES = """
SELECT edge.id,way,metres,seconds,h,w,b,node.x,node.y FROM edge JOIN node ON node.id=edge.b WHERE edge.a=? AND f
UNION ALL
SELECT edge.id,way,metres,seconds,h,w,a,node.x,node.y FROM edge JOIN node ON node.id=edge.a WHERE edge.b=? AND r
"""


class Search:
    def __init__(self, db, height, weight, exclusions):
        self.db = db
        self.height = height
        self.weight = weight
        self.exclusions = exclusions
        self.turns = defaultdict(list)
        for node,src,dst,kind in db.execute("SELECT v,src,dst,kind FROM turn"):
            self.turns[node,src].append((dst,kind))
        self.turn_nodes = {n for n,_ in self.turns}
        self.neighbours = lru_cache(maxsize=40000)(self._neighbours)

    def _neighbours(self, n):
        return list(self.db.execute(EDGES,(n,n)))

    def turn_ok(self, state, way, edge):
        node, incoming_way, incoming_edge = state
        rules = self.turns.get((node,incoming_way), ())
        only = set()
        for dst,kind in rules:
            if kind.startswith("only_"):
                only.add(dst)
            elif dst==way and (kind!="no_u_turn" or incoming_way!=way or incoming_edge==edge):
                return False
        return not only or way in only

    def path(self, start, dest, target_xy, penalty=frozenset(), weather_factors=None):
        weather_factors = weather_factors or {}
        incoming=self.db.execute("""
            SELECT way,h,w FROM edge WHERE b=? AND f
            UNION ALL SELECT way,h,w FROM edge WHERE a=? AND r
        """,(dest,dest))
        if not any(way not in self.exclusions and (not h or self.height<=h) and
                   (not w or self.weight<=w) for way,h,w in incoming):
            return []
        origin = (start,0,0)
        queue = [(0.,0.,origin)]
        costs = {origin:0.}
        parent = {}
        tx,ty = target_xy
        # Lower bound at 60 km/h using a conservative longitudinal scale for the region.
        while queue:
            _,cost,state = heappop(queue)
            if cost!=costs[state]:
                continue
            node = state[0]
            if node==dest:
                route = []
                while state!=origin:
                    before,edge = parent[state]
                    route.append((edge,before[0]))
                    state=before
                return route[::-1]
            for edge,way,metres,seconds,h,w,other,x,y in self.neighbours(node):
                if way in self.exclusions or (h and self.height>h) or (w and self.weight>w):
                    continue
                if state[1] and not self.turn_ok(state,way,edge):
                    continue
                other_state = (other,way,edge) if other in self.turn_nodes else (other,0,0)
                candidate = cost+seconds*(1+weather_factors.get(edge,0))*(1.55 if edge in penalty else 1.)
                if candidate>=costs.get(other_state,math.inf):
                    continue
                costs[other_state]=candidate
                parent[other_state]=(state,edge)
                heuristic = 111000*math.hypot(.85*(x/1e6-tx),y/1e6-ty)*.06
                heappush(queue,(candidate+heuristic,candidate,other_state))
        return []


EDGE_INFO = """SELECT a, way, metres, seconds, shape, h, w, label, roadclass, bridge, {review}
               FROM edge JOIN way ON way.id=edge.way WHERE edge.id=?"""


def turn_instruction(before, after, road):
    """Estimate the change of direction at the joining vertex in local metres."""
    if not before:
        return "Depart along " + road
    junction = before[-1]
    scale = math.cos(math.radians(junction[1]))
    def heading(vertices, sign):
        direction = None
        for x,y in vertices:
            dx,dy = (x-junction[0])*scale, y-junction[1]
            if dx or dy:
                direction = math.degrees(math.atan2(sign*dx, sign*dy))
            if math.hypot(dx,dy)*111200 >= 12:
                break
        return direction
    incoming = heading(islice(reversed(before),1,None), -1)
    outgoing = heading(islice(after,1,None), 1)
    if incoming is None or outgoing is None:
        return "Continue onto " + road
    angle = (outgoing-incoming+180)%360-180
    if abs(angle)<25:
        return "Continue onto " + road
    if abs(angle)>155:
        return "Make a U-turn onto " + road
    side = "right" if angle>0 else "left"
    return ("Bear " if abs(angle)<55 else "Turn ") + side + " onto " + road


def describe(db, path, include_spans=False, *, truck=None, sources=(), edge_review=False):
    points,steps,raw = [],[],[]
    names=Counter()
    metres=seconds=tagged_h=tagged_w=bridges=conditional=0.
    spans=[]
    low_height_ways = low_height_way_ids(sources)
    low_height_matches = set()
    min_h = min_w = None
    edge_info = EDGE_INFO.format(review="conditional OR edge.review" if edge_review else "conditional")
    previous=None
    for edge,from_node in path:
        a,way,length,time,blob,h,w,name,kind,bridge,cond=db.execute(edge_info,(edge,)).fetchone()
        coords=[[x/1e6,y/1e6] for x,y in COORD.iter_unpack(blob)]
        if a!=from_node:
            coords.reverse()
        if previous!=way:
            place=name or ("unnamed "+kind.replace("_"," ")+" road")
            steps.append({"text":turn_instruction(points,coords,place),"metres":0.,"wayId":way})
            raw.append(dict(distance=0.,duration=0.,geometry=dict(coordinates=[])))
        points.extend(coords if not points else coords[1:])
        raw[-1]["geometry"]["coordinates"].extend(coords if not raw[-1]["geometry"]["coordinates"] else coords[1:])
        previous=way
        steps[-1]["metres"]+=length
        raw[-1]["distance"]+=length
        raw[-1]["duration"]+=time
        if name:
            names[name]+=length
        metres+=length
        if include_spans:
            spans.append((edge,metres))
        seconds+=time
        tagged_h+=length*bool(h)
        tagged_w+=length*bool(w)
        if h and (min_h is None or h < min_h):
            min_h = h
        if w and (min_w is None or w < min_w):
            min_w = w
        bridges+=length*bridge
        if way in low_height_ways:
            low_height_matches.add(way)
        conditional+=length*cond
    for step in steps:
        step["metres"]=round(step["metres"])
    km=metres/1000
    base=max(1,round(seconds/60))
    drive=freight_minutes(raw,base,km)
    route=dict(km=round(km,2),drive=drive,rawDrive=base,geometry=points,steps=steps,
                via=", ".join(k for k,_ in names.most_common(3)) or "Mapped regional roads",
                wayIds=list(dict.fromkeys(s["wayId"] for s in steps)),
                truckCoverage=dict(
                    heightTaggedKm=round(tagged_h/1000,3), weightTaggedKm=round(tagged_w/1000,3),
                    heightUnknownKm=round(max(0,metres-tagged_h)/1000,3),
                    weightUnknownKm=round(max(0,metres-tagged_w)/1000,3),
                    minMappedHeightM=min_h/100 if min_h is not None else None,
                    minMappedGrossWeightT=min_w/100 if min_w is not None else None,
                    bridgeKm=round(bridges/1000,3), conditionalKm=round(conditional/1000,3),
                    requiresReviewKm=round(conditional/1000,3) if edge_review else None,
                    mappedLowHeightUnknownWayIds=sorted(low_height_matches),
                    vehicleInput=truck or {}, status="not_verified", source="offline_osm_snapshot",
                    sourceSnapshots=[{"file": p["file"], "snapshotAt": p.get("snapshotAt") or
                                      LEGACY_SNAPSHOT_DATES.get(p.get("sha256"))} for p in sources],
                    limitations=LIMITS))
    if include_spans:
        route["_spans"]=spans
    steps.append({"text":"Arrive at the mapped destination","metres":0})
    return route


def vehicle_limit(value, name, maximum):
    if value is None:
        return 0
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<value<=maximum:
        raise ValueError(f"Invalid {name}. Supply a positive value up to {maximum}.")
    return Decimal(str(value))*100


def regional_directions(origin, destination, *, height_m=None, weight_t=None, blocked_way_ids=(),
                        weather_factors=None, include_spans=False):
    height = vehicle_limit(height_m,"truck height in metres",12)
    weight = vehicle_limit(weight_t,"gross weight in tonnes",250)
    if not isinstance(blocked_way_ids,(list,tuple,set,frozenset)) or len(blocked_way_ids)>100 or any(
            type(i) is not int or not 0<i<2**63 for i in blocked_way_ids):
        raise ValueError("Supply up to 100 valid OpenStreetMap way IDs.")
    if not DATABASE.is_file():
        return None
    with closing(sqlite3.connect(DATABASE.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        meta={k:json.loads(v) for k,v in db.execute("SELECT k,value FROM meta")}
        if not all(covered(p,meta) for p in (origin,destination)):
            return None
        start,end = [snap(db,p) for p in (origin,destination)]
        if start[1]==end[1]:
            raise ValueError("Both points snapped to the same regional junction. Select more distant road entrances.")
        unreachable="No connected regional freight route meets these settings in the downloaded network."
        if start[3]!=end[3]:
            raise ValueError(unreachable)
        search=Search(db,height,weight,set(blocked_way_ids))
        path=search.path(start[1],end[1],end[2],weather_factors=weather_factors)
        if not path:
            raise ValueError(unreachable)
        details = dict(truck={"heightM": height_m, "weightT": weight_t}, sources=meta.get("sources", ()),
                       edge_review=any(row[1] == "review" for row in db.execute("PRAGMA table_info(edge)")))
        routes=[describe(db,path,include_spans,**details)]
        used={edge for edge,_ in path}
        alternate=[] if weather_factors else search.path(start[1],end[1],end[2],used)
        if alternate and any(edge not in used for edge,_ in alternate):
            other=describe(db,alternate,include_spans,**details)
            distinct=sum(db.execute("SELECT metres FROM edge WHERE id=?",(edge,)).fetchone()[0]
                         for edge,_ in alternate if edge not in used)
            if distinct>=max(150,.10*other["km"]*1000) and other["drive"]<=1.65*routes[0]["drive"]:
                routes.append(other)
        search.neighbours.cache_clear()
        return dict(profile=PROFILE,routes=routes,snapped=[{"xy":p[2],"metres":round(p[0])} for p in (start,end)],
                    attribution=meta["attribution"],routingLimits=LIMITS)
