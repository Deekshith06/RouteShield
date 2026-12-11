from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio

from ner import main
from ner.corridor import conditions, weather_at_passage
from ner.road_checks import confirmed_reports, mapped_restriction_ways, regional_way_checks, RegionalAccessHistory


NOW = datetime(2026, 11, 27, 9, tzinfo=timezone.utc)
HOUR = int(NOW.timestamp())
ROAD = [[91.75, 26.25], [91.76, 26.26]]


def weather(rain):
    return {"hourly": {"time": [HOUR + i * 3600 for i in range(len(rain))],
                       "precipitation": rain, "snowfall": [0] * len(rain),
                       "wind_gusts_10m": [0] * len(rain)}}


def test_forecast_selects_preceding_hour_sum_ending_after_passage():
    site = weather([0, 12])
    sample = weather_at_passage(site, HOUR + 60)
    assert sample["rain"] == 12 and sample["validAt"] == "2026-11-27T10:00:00+00:00"
    assert weather_at_passage(site, HOUR + 3601) is None
    site["hourly"]["time"][1] += 3600
    assert weather_at_passage(site, HOUR + 60) is None


def test_partial_forecast_keeps_good_sites_and_rejects_invalid_values():
    # Missing daily metadata for a covered cell must not discard its hourly weather.
    sites = [weather([0, 12]), {"hourly": None}, weather([0, -10]),
             weather([0, float("nan")]), weather([0, 12])]
    result = conditions(ROAD, 30, lambda _: sites, lambda _: {}, NOW)
    assert [sample["at"] for sample in result["weatherSamples"]] == [.1, .9]
    assert result["weatherMinutes"] == 4
    assert result["landslideCovered"] == 5 and not result["landslideChecks"]


def test_short_multi_site_response_is_not_assigned_by_guess():
    result = conditions(ROAD, 30, lambda _: [weather([0, 12])] * 4, lambda _: {}, NOW)
    assert not result["weatherSamples"] and result["weatherMinutes"] == 0


def road_report(points, passability="blocked", way_ids=None):
    return {"incident_type": "landslide", "passability": passability,
            "osm_id": [42] if way_ids is None else way_ids, "geometry": {"coordinates": points}}


def test_verified_road_check_requires_shared_edge_and_unique_id_for_detour():
    parallel = [[x, y + .0001] for x, y in ROAD]
    assert confirmed_reports(ROAD, [road_report(parallel), road_report([ROAD[0], parallel[0]])]) == ([], set())
    assert confirmed_reports(ROAD, [road_report(ROAD[::-1])]) == (["landslide · blocked"], {42})
    assert confirmed_reports(ROAD, [road_report(ROAD, way_ids=[42, 109])]) == (["landslide · blocked"], set())
    assert confirmed_reports(ROAD, [road_report(ROAD, "single_lane")]) == (["landslide · single_lane"], set())


def test_specific_truck_access_takes_precedence_over_general_ban():
    def restrictions(tags):
        way = {"geometry": [{"lon": x, "lat": y} for x, y in ROAD], "id": 42, "tags": tags}
        return mapped_restriction_ways(ROAD, [ROAD[0]], lambda _: {"elements": [way]})
    assert restrictions({"access": "no", "hgv": "designated"}) == {}
    assert restrictions({"access": "yes", "hgv": "private", "name": "Bridge"}) == {42: "Bridge"}


def test_current_way_tags_count_partial_coverage_and_keep_confirmed_restrictions():
    from ner.wide_map import ProviderError
    replies = iter([{"elements":[{"type":"way","id":1,"tags":{"hgv":"no","name":"Hill road"}},
                                  {"type":"way","id":2,"tags":{"highway":"primary"}}]}, None])
    def read(_):
        page=next(replies)
        if page is None:
            raise ProviderError("timeout")
        return page
    flags, checked, requested=regional_way_checks(range(1,260),read)
    assert flags=={1:"Hill road"} and checked==2 and requested==259


def test_prior_way_restriction_keeps_its_original_age_through_outage_and_partial_refresh():
    from ner.wide_map import ProviderError
    ledger = RegionalAccessHistory()
    def blocked(_):
        return {"osm3s": {"timestamp_osm_base": NOW.isoformat()}, "elements": [
            {"type": "way", "id": 1, "tags": {"highway": "primary", "hgv": "no", "name": "Hill road"}}]}
    def outage(_):
        raise ProviderError("timeout")
    def partial(_):
        return {"elements": [{"type": "way", "id": 2, "tags": {"highway": "primary"}}]}
    assert ledger.check([1, 2], blocked, NOW) == ({1: "Hill road"}, {}, 1, 2)
    prior = {1: {"wayId": 1, "label": "Hill road", "observedAt": NOW.isoformat()}}
    assert ledger.check([1, 2], partial, NOW + timedelta(hours=3)) == ({}, prior, 1, 2)
    assert ledger.check([1], blocked, NOW + timedelta(hours=23)) == ({}, prior, 0, 1)
    assert ledger.check([1], outage, NOW + timedelta(days=1)) == ({}, {}, 0, 1)


def test_fresh_access_tags_clear_flag_and_late_older_response_cannot_restore_it():
    ledger = RegionalAccessHistory()
    def read(when, tags):
        return lambda _: {"osm3s": {"timestamp_osm_base": when.isoformat()},
                          "elements": [{"type": "way", "id": 1, "tags": tags}]}
    later = NOW + timedelta(minutes=10)
    restricted = read(NOW, {"highway": "construction"})
    assert ledger.check([1], restricted, NOW)[0] == {1: "OSM way 1"}
    assert ledger.check([1], read(later, {"highway": "primary"}), later) == ({}, {}, 1, 1)
    assert ledger.check([1], restricted, NOW) == ({}, {}, 0, 1)
    assert ledger.check([1], lambda _: {"elements": []}, later) == ({}, {}, 0, 1)


def test_gis_detour_pending_a_new_access_check_is_held_for_review(monkeypatch):
    alternate = [[x + 1, y] for x, y in ROAD]
    def directions(payload, *, verified_blocked_ways=()):
        if verified_blocked_ways:
            return {"engine": "regional", "routes": [{"geometry": alternate, "conditions": {
                "priorRoadRestrictions": [{"wayId": 99, "label": "Hill road", "observedAt": NOW.isoformat()}]}}]}
        return {"engine": "regional", "routes": [{"geometry": ROAD, "conditions": {}}]}
    fetch = AsyncMock(return_value=[road_report(ROAD)])
    monkeypatch.setattr(main, "runtime", lambda: SimpleNamespace(pool=SimpleNamespace(fetch=fetch)))
    monkeypatch.setattr(main.wide_map, "directions", directions)
    result = asyncio.run(main.map_routes({}))
    assert result["routes"][0]["geometry"] == ROAD
    assert "could not verify a detour" in result["routingNote"]


def test_gis_detour_rechecks_new_geometry_and_ignores_client_verified_ids(monkeypatch):
    calls = []
    alternative = [[91.74, 26.25], [91.75, 26.26]]
    def directions(payload, *, verified_blocked_ways=()):
        assert "verifiedBlockedWayIds" not in payload
        calls.append(set(verified_blocked_ways))
        return {"engine": "regional", "routes": [{"geometry": alternative if verified_blocked_ways else ROAD,
                                                    "conditions": {}}]}
    fetch = AsyncMock(return_value=[road_report(ROAD)])
    monkeypatch.setattr(main, "runtime", lambda: SimpleNamespace(pool=SimpleNamespace(fetch=fetch)))
    monkeypatch.setattr(main.wide_map, "directions", directions)
    result = asyncio.run(main.map_routes({"verifiedBlockedWayIds": [999]}))
    assert calls == [set(), {42}] and fetch.await_count == 2
    assert result["routes"][0]["geometry"] == alternative
    assert result["routes"][0]["conditions"]["roadReports"] == []
    assert "excluding the entire matched OSM way" in result["routingNote"]


def test_gis_retains_flagged_route_if_detour_is_also_blocked(monkeypatch):
    def directions(payload, *, verified_blocked_ways=()):
        return {"engine": "regional", "routes": [{"geometry": ROAD, "conditions": {}}]}
    fetch = AsyncMock(return_value=[road_report(ROAD)])
    monkeypatch.setattr(main, "runtime", lambda: SimpleNamespace(pool=SimpleNamespace(fetch=fetch)))
    monkeypatch.setattr(main.wide_map, "directions", directions)
    result = asyncio.run(main.map_routes({}))
    assert fetch.await_count == 2
    assert result["routes"][0]["conditions"]["roadReports"] == ["landslide · blocked"]
    assert "could not verify a detour" in result["routingNote"]
