"""Build the regional, read-only road database. Requires the osmium Python package."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
import tempfile
import sys

import osmium

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from ner.truck_tags import lower_limit, permitted, truck_limits, unsupported_truck_rule

SPEED_KMH = {"motorway": 60, "trunk": 52, "primary": 44, "secondary": 36,
             "tertiary": 30, "unclassified": 24, "residential": 20,
             "living_street": 10, "service": 14}
COORD = struct.Struct("<ii")


def profile(tags):
    kind = tags.get("highway", "")
    base = kind.removesuffix("_link")
    if base not in SPEED_KMH or not permitted(tags):
        return None
    if tags.get("area") == "yes" or tags.get("impassable") == "yes" or tags.get("smoothness") == "impassable":
        return None
    if tags.get("service") in ("parking_aisle", "driveway"):
        return None
    speed = min(SPEED_KMH[base], 30) if kind.endswith("_link") else SPEED_KMH[base]
    limit = tags.get("maxspeed", "")
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?: mph)?", limit):
        legal = float(limit.split()[0]) * (1.609344 if "mph" in limit else 1)
        if legal > 0:
            speed = min(speed, legal)
    return speed


class Inventory(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.seen = set()
        self.junctions = set()
        self.node_limits = {}
        self.turns = set()
        self.ways = set()
        self.unsupported_turns = 0

    def node(self, n):
        if not n.tags:
            return
        height, weight = truck_limits(n.tags)
        review = unsupported_truck_rule(dict(n.tags))
        barred = not permitted(n.tags) or (n.tags.get("barrier") in ("block","bollard","cycle_barrier","stile")
                                          and not any(n.tags.get(k) in ("yes","permissive","designated") for k in ("hgv","motor_vehicle","vehicle")))
        if height or weight or barred or review:
            self.node_limits[n.id] = (height, weight, barred, review)
            self.junctions.add(n.id)

    def way(self, w):
        if w.id in self.ways or not profile(w.tags):
            return
        self.ways.add(w.id)
        for n in w.nodes:
            if n.ref in self.seen:
                self.junctions.add(n.ref)
            self.seen.add(n.ref)

    def relation(self, r):
        if r.tags.get("type") != "restriction":
            return
        if {"hgv", "motor_vehicle", "vehicle"} & set((r.tags.get("except") or "").split(";")):
            return
        rule = r.tags.get("restriction:hgv") or r.tags.get("restriction:motor_vehicle") or r.tags.get("restriction")
        if not rule or not rule.startswith(("only_", "no_")):
            self.unsupported_turns += 1
            return
        members = [(m.role, m.type, m.ref) for m in r.members]
        starts = [n for role,k,n in members if role=="from" and k=="w"]
        ends = [n for role,k,n in members if role=="to" and k=="w"]
        vias = [n for role,k,n in members if role=="via" and k=="n"]
        if not starts or not ends or len(vias)!=1 or any(role=="via" and k=="w" for role,k,n in members):
            self.unsupported_turns += 1
            return
        self.junctions.add(vias[0])
        self.turns.update((vias[0], a, b, rule) for a in starts for b in ends)


SCHEMA = """
CREATE TABLE node(id INTEGER PRIMARY KEY, x INTEGER, y INTEGER, tile INTEGER, component INTEGER);
CREATE TABLE way(id INTEGER PRIMARY KEY, label TEXT, roadclass TEXT, bridge INTEGER, conditional INTEGER);
CREATE TABLE edge(id INTEGER PRIMARY KEY, a INTEGER, b INTEGER, way INTEGER, metres REAL, seconds REAL,
                  f INTEGER, r INTEGER, h INTEGER, w INTEGER, shape BLOB, review INTEGER DEFAULT 0);
CREATE TABLE turn(v INTEGER, src INTEGER, dst INTEGER, kind TEXT);
CREATE TABLE meta(k TEXT PRIMARY KEY, value TEXT);
"""


class Roads(osmium.SimpleHandler):
    def __init__(self, db, inventory):
        super().__init__()
        self.db = db
        self.inventory = inventory
        self.done = set()
        self.parents = {}
        self.missing_locations = 0

    def vertex(self, node):
        n,x,y = node
        if n not in self.parents:
            self.parents[n] = n
            self.db.execute("INSERT INTO node VALUES(?,?,?,?,0)", (n,x,y,(x//10000)*10000+y//10000))

    def root(self, n):
        while n != self.parents[n]:
            self.parents[n] = self.parents[self.parents[n]]
            n = self.parents[n]
        return n

    def way(self, way):
        if way.id not in self.inventory.ways or way.id in self.done or len(way.nodes)<2:
            return
        tags = way.tags
        speed = profile(tags)
        if not speed:
            return
        if any(not n.location.valid() for n in way.nodes):
            self.missing_locations += 1
            return
        points = [(n.ref, round(n.lon*1e6), round(n.lat*1e6)) for n in way.nodes]
        self.done.add(way.id)
        one = tags.get("oneway:hgv") or tags.get("oneway:motor_vehicle") or tags.get("oneway")
        if not one and (tags.get("junction")=="roundabout" or tags.get("highway")=="motorway"):
            one = "yes"
        f = one != "-1" and permitted(tags, ":forward")
        r = one not in ("yes","1","true") and permitted(tags, ":backward")
        if not f and not r:
            return
        way_h, way_w = truck_limits(tags)
        conditional = unsupported_truck_rule(dict(tags))
        self.db.execute("INSERT INTO way VALUES(?,?,?,?,?)", (way.id,tags.get("name") or tags.get("ref") or "",tags["highway"],
                        bool(tags.get("bridge") and tags.get("bridge")!="no"),conditional))
        start = 0
        metres = 0.
        for i in range(1,len(points)):
            n,x,y = points[i]
            _,px,py = points[i-1]
            metres += math.hypot((x-px)*.1112*math.cos(math.radians((y+py)/2e6)), (y-py)*.1112)
            if i < len(points)-1 and n not in self.inventory.junctions and metres<220:
                continue
            part = points[start:i+1]
            if part[0][0] != n and metres>0:
                ah,aw,closed_a,review_a = self.inventory.node_limits.get(part[0][0],(0,0,False,False))
                bh,bw,closed_b,review_b = self.inventory.node_limits.get(n,(0,0,False,False))
                if not (closed_a or closed_b):
                    self.vertex(part[0])
                    self.vertex(part[-1])
                    self.parents[self.root(n)] = self.root(part[0][0])
                    shape = b"".join(COORD.pack(x,y) for _,x,y in part)
                    self.db.execute("INSERT INTO edge(a,b,way,metres,seconds,f,r,h,w,shape,review) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                    (part[0][0],n,way.id,metres,metres*3.6/speed,f,r,lower_limit(way_h,ah,bh),
                                     lower_limit(way_w,aw,bw),shape,review_a or review_b))
            start,metres = i,0.


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda:f.read(4*1024*1024),b""):
            sha.update(part)
    return sha.hexdigest()


def source_metadata(path):
    with osmium.io.Reader(str(path), osmium.osm.osm_entity_bits.NOTHING) as reader:
        timestamp = reader.header().get("osmosis_replication_timestamp") or None
    return {"file": path.name, "sha256": digest(path), "snapshotAt": timestamp}


def build(inputs, output, footprint, extra_bounds):
    inventory = Inventory()
    for path in inputs:
        inventory.apply_file(str(path))
    inventory.seen.clear()
    print(f"{len(inventory.ways):,} road ways inventoried",flush=True)
    fd, destination = tempfile.mkstemp(dir=output.parent, suffix=".building")
    os.close(fd)
    db = sqlite3.connect(destination)
    try:
        db.execute("PRAGMA synchronous=OFF")
        db.execute("PRAGMA journal_mode=OFF")
        db.executescript(SCHEMA)
        roads = Roads(db, inventory)
        for path in inputs:
            roads.apply_file(str(path), locations=True, idx="sparse_mem_array")
        db.executemany("UPDATE node SET component=? WHERE id=?", ((roads.root(n),n) for n in roads.parents))
        db.executemany("INSERT INTO turn VALUES(?,?,?,?)", sorted(inventory.turns))
        metadata = {"sources":[source_metadata(p) for p in inputs], "footprint":json.loads(footprint.read_text()),
                    "additionalBounds":extra_bounds, "unsupportedTurnRelations":inventory.unsupported_turns,
                    "missingLocationWays":roads.missing_locations, "attribution":"© OpenStreetMap contributors, ODbL 1.0 · Geofabrik extract"}
        for name in ("way","node","edge","turn"):
            metadata[name+"Count"] = db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0]
        counts = db.execute("SELECT COUNT(CASE WHEN h>0 THEN 1 END), COUNT(CASE WHEN w>0 THEN 1 END), "
                            "COUNT(CASE WHEN review>0 THEN 1 END) FROM edge").fetchone()
        metadata["edgeLimitCounts"] = dict(zip(("height", "grossWeight", "nodeReview"), counts))
        db.executemany("INSERT INTO meta VALUES(?,?)",((k,json.dumps(v)) for k,v in metadata.items()))
        db.executescript("CREATE INDEX edge_a ON edge(a); CREATE INDEX edge_b ON edge(b); CREATE INDEX node_tile ON node(tile);")
        db.commit()
        print({k:v for k,v in metadata.items() if k!="footprint"},flush=True)
    except BaseException:
        db.close()
        Path(destination).unlink(missing_ok=True)
        raise
    db.close()
    os.replace(destination,output)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs",nargs="*",type=Path,default=[ROOT/"datasets/north-eastern-zone.osm.pbf"])
    p.add_argument("--output",type=Path,default=ROOT/"backend/ner/ner_roads.sqlite")
    p.add_argument("--footprint",type=Path,default=ROOT/"datasets/north-eastern-zone.geojson")
    p.add_argument("--extra-bounds",nargs=4,action="append",type=float,default=[],metavar=("WEST","SOUTH","EAST","NORTH"))
    args=p.parse_args()
    build(args.inputs,args.output,args.footprint,args.extra_bounds)
