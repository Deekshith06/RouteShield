from datetime import datetime, timezone

from ner import wide_map
from ner.corridor import conditions
from ner.road_checks import RegionalAccessHistory


NOW = datetime(2026, 11, 27, 9, tzinfo=timezone.utc)
ROAD = [[91.75, 26.25], [91.76, 26.26]]
SCHEDULE = {"crew": 1, "limit": 420, "rest": 60, "stop": 0}


def provider_error(code):
    def read(*_):
        raise wide_map.ProviderError("Detailed provider message must not reach the client", code=code)
    return read


def forecast():
    hour = int(NOW.timestamp())
    return {"hourly": {"time": [hour, hour+3600], "precipitation": [0, 4],
                       "snowfall": [0, 0], "wind_gusts_10m": [0, 10]}}


def test_unavailable_forecast_is_not_zero_weather_evidence():
    c = conditions(ROAD, 30, provider_error("timeout"), lambda _: {}, NOW)
    assert c["forecastStatus"] == "unavailable" and c["forecastDetail"] == "timeout"
    assert not c["weatherSamples"]


def test_forecast_distinguishes_partial_from_complete():
    rows = [forecast(), forecast(), {}, forecast(), forecast()]
    c = conditions(ROAD, 30, lambda _: rows, lambda _: {}, NOW)
    assert c["forecastStatus"] == "partial" and c["forecastDetail"] == "missing_passage_forecast"
    rows[2] = forecast()
    c = conditions(ROAD, 30, lambda _: rows, lambda _: {}, NOW)
    assert c["forecastStatus"] == "complete" and "forecastDetail" not in c


def test_live_road_coverage_requires_known_fresh_timestamp(monkeypatch):
    monkeypatch.setattr(wide_map, "regional_access", RegionalAccessHistory())
    monkeypatch.setattr(wide_map.weather_service, "read", provider_error("rate_limited"))
    monkeypatch.setattr(wide_map.quake_service, "read", provider_error("timeout"))
    response = {"elements": [{"type":"way", "id":42, "tags":{"highway":"primary"}}]}
    monkeypatch.setattr(wide_map.roads_service, "read", lambda *_: response)

    def evaluate():
        result = {"routes": [{"geometry":ROAD, "drive":30, "wayIds":[42]}]}
        wide_map.enrich_routes(result, NOW, SCHEDULE, regional=True)
        return result["routes"][0]["conditions"]

    c = evaluate()
    assert c["roadAccessStatus"] == "unavailable" and c["mappedRoads"] is None
    assert c["roadAccessDetail"] == "missing_fresh_data"
    response["osm3s"] = {"timestamp_osm_base": NOW.isoformat()}
    c = evaluate()
    assert c["roadAccessStatus"] == "complete" and c["mappedRoads"] == []
    monkeypatch.setattr(wide_map.roads_service, "read", provider_error("backoff"))
    c = evaluate()
    assert c["roadAccessStatus"] == "unavailable" and c["roadAccessDetail"] == "backoff"


def test_explicit_offline_mode_distinguished_from_provider_failure(monkeypatch):
    monkeypatch.setattr(wide_map.Service, "offline_demo", True)
    data = {"routes": [{"geometry":ROAD, "drive":30, "wayIds":[42]}]}
    wide_map.enrich_routes(data, NOW, SCHEDULE, regional=True)
    c = data["routes"][0]["conditions"]
    assert c["forecastStatus"] == c["roadAccessStatus"] == "offline"
    assert c["mappedRoads"] is None
