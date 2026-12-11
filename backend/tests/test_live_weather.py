from datetime import datetime, timezone
from email.utils import formatdate
from io import BytesIO
import json
from urllib.error import HTTPError

from ner import live_weather
from ner.corridor import conditions
from ner.wide_map import ProviderError

NOW = datetime(2026, 11, 27, 9, tzinfo=timezone.utc)
T = int(NOW.timestamp())
ROAD = [[91.75, 26.25], [91.76, 26.26]]


def weather(rain=8):
    return {"hourly": {"time": [T, T+3600], "precipitation": [0, rain],
                       "snowfall": [0, 0], "wind_gusts_10m": [0, 10]}}


def fail(_):
    raise ProviderError(code="timeout")


def analyze(tmp_path, read, *, offline=False, now=NOW):
    return conditions(ROAD, 30, read, lambda _: {}, now, offline=offline,
                      forecast_cache=live_weather.ForecastCache(tmp_path / "cache.sqlite3"))


def test_cache_restarts_and_old_forecast_never_counts_or_adds_delay(tmp_path, monkeypatch):
    monkeypatch.setattr(live_weather, "time", lambda: T)
    c = analyze(tmp_path, lambda _: [weather()] * 5)
    assert c["forecastStatus"] == "complete" and c["weatherMinutes"] > 0
    assert c["forecastSources"][0]["freshness"] == "fresh"
    assert c["forecastSources"][0]["retrievedAt"] == NOW.isoformat()
    assert analyze(tmp_path, fail)["forecastStatus"] == "complete"  # unexpired persisted forecast
    assert analyze(tmp_path, fail, offline=True)["forecastStatus"] == "offline"
    monkeypatch.setattr(live_weather, "time", lambda: T + 901)
    for offline in (False, True):
        c = analyze(tmp_path, fail, offline=offline)
        assert c["forecastStatus"] == ("offline" if offline else "unavailable")
        assert c["forecastStalePoints"] == 5 and len(c["weatherSamples"]) == c["weatherMinutes"] == 0
        assert c["forecastSources"][0]["freshness"] == "stale"
        assert "factor" not in c["forecastStaleSamples"][0]
    monkeypatch.setattr(live_weather, "time", lambda: T + 86401)
    assert analyze(tmp_path, fail)["forecastStalePoints"] == 0


def test_gfs_fills_only_missing_locations(tmp_path, monkeypatch):
    monkeypatch.setattr(live_weather, "time", lambda: T)
    calls = []

    def read(url):
        calls.append(url)
        if "models=gfs_seamless" in url:
            return [weather(1)] * 5
        return [weather(), {}, {}, weather(), weather()]

    c = analyze(tmp_path, read)
    assert len(calls) == 2 and c["forecastStatus"] == "complete"
    sources = [s["source"]["dataset"] for s in c["weatherSamples"]]
    assert sources == ["best-match", "noaa-gfs", "noaa-gfs", "best-match", "best-match"]


def test_provider_outage_does_not_request_second_model_and_no_fake_met_contact(tmp_path, monkeypatch):
    monkeypatch.setattr(live_weather, "time", lambda: T)
    monkeypatch.delenv("ROUTESHIELD_MET_USER_AGENT", raising=False)
    calls = []

    def read(url):
        calls.append(url)
        return fail(url)

    c = analyze(tmp_path, read)
    assert len(calls) == 1 and c["forecastStatus"] == "unavailable"
    assert c["forecastPartialPoints"] == c["forecastStalePoints"] == 0


def test_met_rain_only_fallback_and_offline_label(tmp_path, monkeypatch):
    monkeypatch.setattr(live_weather, "time", lambda: T)
    monkeypatch.setenv("ROUTESHIELD_MET_USER_AGENT", "TestSuite/mock (offline fixture)")

    class Reply(BytesIO):
        headers = {"Expires": formatdate(T + 1800, usegmt=True),
                   "Last-Modified": formatdate(T - 60, usegmt=True)}

    def response(request, **kw):
        assert request.get_header("User-agent") == "TestSuite/mock (offline fixture)"
        payload = {"properties": {"meta": {"updated_at": NOW.isoformat(),
                                          "units": {"precipitation_amount": "mm"}},
                                 "timeseries": [{"time": NOW.isoformat(), "data": {
                                     "next_1_hours": {"details": {"precipitation_amount": 8}}}}]}}
        return Reply(json.dumps(payload).encode())

    monkeypatch.setattr(live_weather, "urlopen", response)
    c = analyze(tmp_path, fail)
    assert c["forecastStatus"] == "partial" and c["forecastPartialPoints"] == 5
    assert not c["weatherSamples"] and c["weatherMinutes"] > 0
    assert c["forecastPartialSamples"][0]["snow"] is None
    assert c["forecastSources"][0]["issuedAt"] == NOW.isoformat()

    def no_network(*args, **kwargs):
        raise AssertionError("Offline must not call any forecast provider")

    monkeypatch.setattr(live_weather, "urlopen", no_network)
    c = analyze(tmp_path, no_network, offline=True)
    assert c["forecastStatus"] == "offline" and c["forecastStalePoints"] == 5
    assert c["weatherMinutes"] == 0 and not c["forecastPartialPoints"]


def test_met_conditional_revalidation_respects_expiry(monkeypatch):
    prior = dict(provider="met-norway", data=[[T, 2, None]], retrieved=T-1500, issued=T-1800,
                 expires=T-20, last_modified=formatdate(T-1800, usegmt=True))

    def not_modified(request, **kw):
        assert request.get_header("If-modified-since") == prior["last_modified"]
        raise HTTPError(request.full_url, 304, "Not changed",
                        {"Expires": formatdate(T+900, usegmt=True)}, None)

    monkeypatch.setattr(live_weather, "urlopen", not_modified)
    record = live_weather._met_get(live_weather.MET_URL, "fixture", prior, T)
    assert record["expires"] == T+900 and record["issued"] == prior["issued"]
