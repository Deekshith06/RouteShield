from datetime import datetime, timedelta, timezone
import math
import json
import sqlite3

import pytest

from ner.regional_routes import DATABASE, describe, low_height_way_ids, regional_directions, vehicle_limit
from ner.road_checks import RegionalAccessHistory, mapped_restriction_ways, regional_way_checks
from ner.truck_tags import dimension, truck_limits, unsupported_truck_rule
from ner.wide_map import ProviderError


AT = datetime(2026, 11, 27, 9, tzinfo=timezone.utc)
A, B = (91.75394, 26.180598), (91.883, 25.578)


@pytest.mark.parametrize(("text", "is_height", "expected"), [
    ("4.1", True, 410), ("13'11\"", True, 424), ("420 cm", True, 420),
    ("10.009 t", False, 1000), ("10505 kg", False, 1050), ("1 st", False, 90),
    ("default", True, 0), ("4 m;5 m", True, 0), ("10 t @ (wet)", False, 0),
    ("10 tons", False, 0), ("3 t", True, 0), ("13'15\"", True, 0),
])
def test_parse_single_explicit_units_never_round_a_limit_up(text, is_height, expected):
    assert dimension(text, is_height) == expected


def test_strictest_physical_and_legal_dimensions_keep_unsupported_types_unresolved():
    values = {"maxheight": "5", "maxheight:physical": "4", "maxweight": "20",
              "maxweight:hgv": "12.5", "maxweightrating": "8", "maxaxleload": "6"}
    assert truck_limits(values) == (400, 1250)
    assert unsupported_truck_rule(values)
    assert unsupported_truck_rule({"hgv:conditional": "no @ (wet)"})
    assert unsupported_truck_rule({"maxheight": "unknown"})
    assert not unsupported_truck_rule({"maxheight": "4.1"})
    assert vehicle_limit(4.1, "height", 12) == 410


def ways(date, tags):
    return lambda _: {"osm3s": {"timestamp_osm_base": date.isoformat()}, "elements": [
        {"type": "way", "id": 3, "tags": {"highway": "primary", "name": "Hill Road", **tags}}
    ]}


def test_online_snapshot_observations_are_reused_per_vehicle_and_expire():
    ledger = RegionalAccessHistory()
    first = ways(AT, {"maxheight": "4.1", "maxweight:hgv": "15", "maxweightrating": "7"})
    assert ledger.check([3], first, AT, height_m=4.1, weight_t=15) == ({}, {}, 1, 1)
    flag = "Hill Road · mapped height limit 4.1 m; mapped loaded weight limit 15 t"
    assert ledger.check([3], first, AT, height_m=4.11, weight_t=15.01) == ({3: flag}, {}, 1, 1)

    def outage(_):
        raise ProviderError("timeout")

    assert ledger.check([3], outage, AT + timedelta(hours=2), height_m=4.11)[1][3]["label"] == (
        "Hill Road · mapped height limit 4.1 m")
    assert ledger.check([3], outage, AT + timedelta(hours=2), height_m=4.1, weight_t=15)[1] == {}
    # A conflicting page with the identical observation date cannot clear it.
    assert ledger.check([3], ways(AT, {}), AT, height_m=4.11)[0]
    assert ledger.check([3], outage, AT + timedelta(days=1), height_m=4.11)[1] == {}
    # Fresh tags can clear a restriction before its age budget expires.
    ledger = RegionalAccessHistory()
    assert ledger.check([3], first, AT, height_m=4.11)[0]
    newer = AT + timedelta(minutes=10)
    assert ledger.check([3], ways(newer, {}), newer, height_m=4.11) == ({}, {}, 1, 1)


def test_access_blocks_remain_distinct_from_dimensions_and_requires_highway():
    assert regional_way_checks([3], ways(AT, {"hgv": "no", "maxheight": "10"}), height_m=2)[0] == {3: "Hill Road"}
    assert regional_way_checks([3], ways(AT, {"hgv": "destination"}))[0] == {3: "Hill Road"}
    assert regional_way_checks([3], ways(AT, {"hgv:forward": "no", "hgv:backward": "private"}))[0] == {3: "Hill Road"}
    assert regional_way_checks([3], ways(AT, {"hgv:forward": "no"}))[0] == {}
    assert regional_way_checks([3], ways(AT, {"access": "no", "hgv": "yes"}))[0] == {}


def test_online_geometry_match_does_not_flag_neighboring_road():
    parallel = [(x, y + .01) for x, y in (A, B)]
    def provider(_):
        return {"elements": [
            {"id": i, "tags": {"highway": "primary", "maxweight:hgv": "12"},
             "geometry": [{"lon": x, "lat": y} for x, y in points]}
            for i, points in [(1, (A, B)), (2, parallel)]
        ]}
    assert mapped_restriction_ways([A, B], [A], provider) == {}
    assert mapped_restriction_ways([A, B], [A], provider, weight_t=12.1) == {
        1: "OSM way 1 · mapped loaded weight limit 12 t"}


def test_real_offline_routes_report_unmapped_length_without_claiming_clearance():
    result = regional_directions(A, B, height_m=3.8, weight_t=15)
    for path in result["routes"]:
        data = path["truckCoverage"]
        assert data["status"] == "not_verified" and data["source"] == "offline_osm_snapshot"
        assert data["vehicleInput"] == {"heightM": 3.8, "weightT": 15}
        assert math.isclose(data["heightTaggedKm"] + data["heightUnknownKm"], path["km"], abs_tol=.006)
        assert math.isclose(data["weightTaggedKm"] + data["weightUnknownKm"], path["km"], abs_tol=.006)
        assert data["heightUnknownKm"] > 0 and data["minMappedGrossWeightT"] is None
        sources = {row["file"]: row["snapshotAt"] for row in data["sourceSnapshots"]}
        assert sources == {"north-eastern-zone.osm.pbf": "2026-11-27T21:21:21Z",
                           "siliguri-connector.osm.pbf": None}


def test_verified_snapshot_marks_below_default_without_assigning_a_height():
    with sqlite3.connect(DATABASE.as_uri()+"?mode=ro&immutable=1", uri=True) as db:
        sources = json.loads(db.execute("SELECT value FROM meta WHERE k='sources'").fetchone()[0])
        assert 1051745188 in low_height_way_ids(sources)
        assert low_height_way_ids(sources[:1]) == frozenset()
        edge, node = db.execute("SELECT id,a FROM edge WHERE way=1051745188 LIMIT 1").fetchone()
        selected = describe(db, [(edge, node)], sources=sources)
    coverage = selected["truckCoverage"]
    assert coverage["mappedLowHeightUnknownWayIds"] == [1051745188]
    assert coverage["status"] == "not_verified" and coverage["minMappedHeightM"] is None
