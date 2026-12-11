from datetime import datetime, timezone
from threading import Lock
from urllib.parse import urlencode
import os

from .truck_tags import ACCESS_KEYS, HEIGHT_KEYS, TRANSIT_DENIED, WEIGHT_KEYS, exceeds, permitted, truck_limits


OVERPASS=os.environ.get("ROUTESHIELD_OVERPASS_URL","https://overpass-api.de/api/interpreter")


def road_edges(points):
    """Canonical adjacent vertices, quantized to about a metre for OSRM precision."""
    keys = [(round(p[0], 5), round(p[1], 5)) for p in points]
    return {tuple(sorted((a, b))) for a, b in zip(keys, keys[1:]) if a != b}


def confirmed_reports(points, reports):
    """A crossing or a parallel road near a verified report is insufficient."""
    candidate = road_edges(points)
    labels = set()
    blocked_ways = set()
    for row in reports:
        if candidate.isdisjoint(road_edges(row["geometry"]["coordinates"])):
            continue
        labels.add(f"{row['incident_type']} · {row['passability']}")
        if row["passability"] == "blocked" and len(row["osm_id"]) == 1:
            blocked_ways.add(row["osm_id"][0])
    return sorted(labels), blocked_ways


def restricted_for_truck(tags):
    return (tags.get("highway") in ("construction", "proposed")
            or tags.get("impassable") == "yes" or tags.get("smoothness") == "impassable"
            or not permitted(tags))


def restriction_label(way_id, tags, height_m=None, weight_t=None, *, require_highway=False):
    label = tags.get("name") or tags.get("ref") or f"OSM way {way_id}"
    if not isinstance(label, str):
        label = f"OSM way {way_id}"
    if restricted_for_truck(tags) or (require_highway and not tags.get("highway")):
        return label
    # Live way snapshots have no verified direction of travel, so a ban in just
    # one direction cannot safely be inferred to apply to the selected path.
    if not permitted(tags, ":forward") and not permitted(tags, ":backward"):
        return label
    height, weight = truck_limits(tags)
    reasons = []
    if exceeds(height, height_m):
        reasons.append(f"mapped height limit {height/100:g} m")
    if exceeds(weight, weight_t):
        reasons.append(f"mapped loaded weight limit {weight/100:g} t")
    return f"{label} · {'; '.join(reasons)}" if reasons else None


def _regional_tag_batches(requested, reader):
    """Yield usable way tags and the snapshot date for each successful Overpass page."""
    from .wide_map import ProviderError
    for i in range(0, len(requested), 250):
        batch = requested[i:i+250]
        clause = ",".join(map(str,batch))
        query = f"[out:json][timeout:6];way(id:{clause});out tags;"
        try:
            data = reader(OVERPASS+"?"+urlencode({"data":query}))
        except ProviderError:
            break
        if not isinstance(data,dict) or data.get("remark") or not isinstance(data.get("elements"),list):
            break
        observations = {}
        for way in data["elements"]:
            if not isinstance(way, dict) or way.get("type") != "way" or way.get("id") not in batch:
                continue
            way_id = way["id"]
            tags = way.get("tags", {})
            if not isinstance(tags, dict):
                continue
            # Keep raw observations independent of the profile in this request.
            observations[way_id] = {k: v for k, v in tags.items() if isinstance(k, str) and isinstance(v, str)}
        metadata = data.get("osm3s")
        yield observations, metadata.get("timestamp_osm_base") if isinstance(metadata, dict) else None


def regional_way_checks(way_ids, reader, *, height_m=None, weight_t=None):
    """One-off check without prior observations."""
    requested = sorted(set(way_ids))
    tags = {}
    for page, _ in _regional_tag_batches(requested, reader):
        tags.update(page)
    flagged = {way: restriction_label(way, values, height_m, weight_t, require_highway=True)
               for way, values in tags.items()}
    return {way: label for way, label in flagged.items() if label}, len(tags), len(requested)


class RegionalAccessHistory:
    """Reconcile overlapping way lookups, keeping route-level coverage explicit."""
    def __init__(self):
        self.records = {}
        self.lock = Lock()
        self.last_prune = 0

    def check(self, way_ids, reader, now, *, require_timestamp=False, height_m=None, weight_t=None):
        requested = sorted(set(way_ids))
        clock = int(now.timestamp())
        # Cache hits within a quarter hour must never advance an observation's age.
        bucket_start = clock // 900 * 900
        observed = {}
        for page, timestamp in _regional_tag_batches(requested, reader):
            if require_timestamp and timestamp is None:
                continue
            observed_at = bucket_start
            if timestamp is not None:
                try:
                    stamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    if stamp.utcoffset() is None:
                        continue
                    observed_at = int(stamp.timestamp())
                except (AttributeError, TypeError, ValueError, OverflowError):
                    continue
                if observed_at > clock:
                    continue
            observed.update({way: (observed_at, label) for way, label in page.items()})

        current, previous = {}, {}
        checked = 0
        with self.lock:
            cutoff = clock - 86400
            if clock >= self.last_prune + 900:
                self.records = {way: row for way, row in self.records.items() if row[0] > cutoff}
                self.last_prune = clock
            for way in requested:
                new = observed.get(way)
                record = self.records.get(way)
                if new and new[0] > cutoff and (record is None or new[0] > record[0]):
                    self.records[way] = record = new
                if record is None or record[0] <= cutoff:
                    continue
                stamp, tags = record
                label = restriction_label(way, tags, height_m, weight_t, require_highway=True)
                if new and new[0] == stamp and clock - stamp < 3600:
                    checked += 1
                    if label:
                        current[way] = label
                elif label:
                    previous[way] = {"wayId": way, "label": label,
                                     "observedAt": datetime.fromtimestamp(stamp, timezone.utc).isoformat()}
        return current, previous, checked, len(requested)


def mapped_restriction_ways(points, samples, reader, *, height_m=None, weight_t=None):
    """Match a consecutive road segment to mapped restrictions near forecast checkpoints."""
    clauses=[]
    denied = "|".join(sorted(TRANSIT_DENIED))
    selectors = ['["highway"~"^(construction|proposed)$"]',
                 '["highway"]["impassable"="yes"]', '["highway"]["smoothness"="impassable"]'] + [
        f'["highway"]["{key}"~"^({denied})$"]' for access in ACCESS_KEYS
        for key in (access, access + ":forward", access + ":backward")]
    if height_m is not None:
        selectors.extend(f'["highway"]["{key}"]' for key in HEIGHT_KEYS)
    if weight_t is not None:
        selectors.extend(f'["highway"]["{key}"]' for key in WEIGHT_KEYS)
    for lon,lat in samples:
        area=f"(around:1500,{lat:.4f},{lon:.4f})"
        for selector in selectors:
            clauses.append("way"+selector+area+";")
    query="[out:json][timeout:6];("+"".join(clauses)+");out geom 500;"
    data=reader(OVERPASS+"?"+urlencode({"data":query}))
    if not isinstance(data,dict) or data.get("remark") or not isinstance(data.get("elements"),list) or len(data["elements"])>=500: return None
    edges = road_edges(points)
    flags={}
    for way in data["elements"]:
        if not isinstance(way, dict) or not isinstance(way.get("tags"), dict) or type(way.get("id")) is not int:
            continue
        coordinates = way.get("geometry")
        if not isinstance(coordinates, list) or any(not isinstance(p, dict) or type(p.get("lon")) not in (int, float)
                                                     or type(p.get("lat")) not in (int, float) for p in coordinates):
            continue
        coords = [(p["lon"], p["lat"]) for p in coordinates]
        label = restriction_label(way["id"], way["tags"], height_m, weight_t)
        if label and not edges.isdisjoint(road_edges(coords)):
            flags[way["id"]] = label
    return flags


def mapped_restrictions(points, samples, reader, *, height_m=None, weight_t=None):
    ways = mapped_restriction_ways(points, samples, reader, height_m=height_m, weight_t=weight_t)
    return sorted(set(ways.values())) if ways is not None else None
