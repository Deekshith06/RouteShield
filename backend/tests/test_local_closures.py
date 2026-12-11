from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import sqlite3
from threading import Thread

import pytest

from ner import planner_server, wide_map
from ner.local_closures import ClosureLog


GUWAHATI = [91.75394, 26.180598]
SHILLONG = [91.883, 25.578]
WAY = 977963755


@pytest.fixture
def log(tmp_path):
    return ClosureLog(tmp_path / "test-report.sqlite")


def report(log, way=WAY):
    return log.apply({"action": "report", "wayId": way,
                      "source": "Synthetic classroom report fixture",
                      "note": "Simulated closure, not a road status report"})


def confirm(log, record, hours=1):
    return log.apply({"action": "confirm", "id": record["id"], "hours": hours,
                      "source": "Synthetic reviewer evidence fixture"})


def test_expiry_preserves_original_evidence_and_requires_review(tmp_path):
    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    log = ClosureLog(tmp_path / "r.sqlite", clock=lambda: now)
    original = report(log)
    assert original["state"] == "pending" and log.active() == ()
    with pytest.raises(ValueError, match="already"):
        report(log)
    with pytest.raises(ValueError, match="1 to 72"):
        confirm(log, original, 73)
    approved = confirm(log, original)
    assert approved["state"] == "confirmed" and log.active() == (WAY,)
    assert approved["reportSource"] == original["source"]
    now += timedelta(hours=1)
    assert log.active() == () and log.reports()[0]["state"] == "expired"
    assert log.snapshot()[1][0]["state"] == "expired"
    renewed = confirm(log, original)
    assert renewed["id"] != approved["id"] and log.active() == (WAY,)
    reloaded = ClosureLog(log.path, clock=lambda: now)
    assert [r["state"] for r in reloaded.reports()] == ["confirmed", "expired"]
    resolved = reloaded.apply({"action": "resolve", "id": renewed["id"]})
    assert resolved["state"] == "resolved" and log.active() == ()
    assert reloaded.snapshot()[1] == []


def test_unknown_or_untrusted_way_is_never_saved(log):
    with pytest.raises(ValueError, match="not in the downloaded"):
        report(log, 2**52)
    with pytest.raises(ValueError, match="valid"):
        report(log, True)
    assert log.reports() == []


def test_current_closure_cannot_be_bypassed_through_online_route(log, monkeypatch):
    monkeypatch.setattr(planner_server, "CLOSURES", log)
    confirm(log, report(log))
    monkeypatch.setattr(wide_map, "online_directions",
                        lambda *_: pytest.fail("Online fallback bypassed the closure"))
    with pytest.raises(ValueError, match="active exclusions"):
        planner_server.local_directions({"from": GUWAHATI, "to": SHILLONG, "engine": "online"})


def test_real_regional_route_respects_review_state_when_live_feeds_fail(log, monkeypatch):
    monkeypatch.setattr(planner_server, "CLOSURES", log)
    monkeypatch.setenv("ROUTESHIELD_STATE_DIR", str(log.path.parent))
    monkeypatch.delenv("ROUTESHIELD_MET_USER_AGENT", raising=False)
    def outage(*_args, **_kwargs):
        raise wide_map.ProviderError(code="timeout")
    monkeypatch.setattr(wide_map.Service, "read", outage)
    trip = {"from": GUWAHATI, "to": SHILLONG}
    pending = report(log)
    before = planner_server.local_directions(trip)
    assert WAY in before["routes"][0]["wayIds"]
    assert before["routes"][0]["conditions"]["localClosureReview"]
    assert before["routes"][0]["conditions"]["localClosureAlerts"][0]["state"] == "pending"
    confirm(log, pending)
    after = planner_server.local_directions(trip)
    assert (before["localClosureRevision"] != after["localClosureRevision"]
            and after["routes"][0]["km"] > before["routes"][0]["km"])
    assert all(WAY not in route["wayIds"] and route["conditions"]["localClosureExclusions"] == 1
               for route in after["routes"])
    assert all(route["conditions"].get("roadReports") is None for route in after["routes"])
    log.apply({"action": "resolve", "id": pending["id"]})
    restored = planner_server.local_directions(trip)
    assert restored["localClosureRevision"] != before["localClosureRevision"]
    assert restored["routes"][0]["conditions"]["localClosureAlerts"] == []
    assert WAY in restored["routes"][0]["wayIds"]


@pytest.fixture
def api(log, monkeypatch):
    monkeypatch.setattr(planner_server, "CLOSURES", log)
    with ThreadingHTTPServer(("127.0.0.1", 0), planner_server.Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        def call(path, method="GET", payload=None, **headers):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=8)
            try:
                conn.request(method, path, None if payload is None else json.dumps(payload), headers=headers)
                response = conn.getresponse()
                raw = response.read()
                return response.status, json.loads(raw) if response.headers.get_content_type() == "application/json" else raw
            finally:
                conn.close()
        try:
            yield call
        finally:
            server.shutdown()
            worker.join(3)


def test_loopback_write_token_and_explicit_review(api):
    path = planner_server.LOCAL_CLOSURES
    status, info = api(path)
    assert status == 200 and info["reports"] == []
    assert api(path, Host="elsewhere.local")[0] == 403
    assert api(path, Origin="https://elsewhere.local")[0] == 403
    data = {"action": "report", "wayId": WAY, "source": "Synthetic classroom exercise",
            "note": "Simulation for endpoint test"}
    valid = {"X-RouteShield-Local-Token": info["writeToken"], "Content-Type": "application/json"}
    assert api(path, "POST", data, **{"Content-Type": "application/json"})[0] == 403
    assert api(path, "POST", data, Origin="http://invalid.test", **valid)[0] == 403
    assert api(path, "POST", data, **{"Sec-Fetch-Site": "same-site", **valid})[0] == 403
    revision = api(path + "/status")[1]
    status, result = api(path, "POST", data, **valid)
    assert status == 200 and result["report"]["state"] == "pending"
    assert api(path + "/status")[1] != revision
    pending_revision = api(path + "/status")[1]
    status, result = api(path, "POST", {"id": result["report"]["id"], "hours": 1,
                         "action": "confirm", "source": "Synthetic test fixture"}, **valid)
    assert status == 200 and result["report"]["state"] == "confirmed"
    assert api(path + "/status")[1] != pending_revision


def test_storage_failure_does_not_silently_drop_local_closures(api, log, monkeypatch):
    def unavailable():
        raise sqlite3.OperationalError("unavailable")
    monkeypatch.setattr(log, "snapshot", unavailable)
    assert api(planner_server.LOCAL_STATUS)[0] == 503
    assert api("/api/v1/map/routes", "POST", {"from": GUWAHATI, "to": SHILLONG})[0] == 503


def test_faculty_demo_does_not_read_mutable_local_review(api, log, monkeypatch):
    monkeypatch.setattr(wide_map.Service, "offline_demo", True)
    assert not api("/api/v1/capabilities")[1]["localClosureReview"]
    assert api(planner_server.LOCAL_CLOSURES)[0] == 404


def test_public_mode_disables_mutable_local_review_while_keeping_online_lookups(api, log, monkeypatch):
    monkeypatch.setattr(planner_server, "PUBLIC_MODE", True)
    monkeypatch.setattr(log, "snapshot", lambda: pytest.fail("Public mode must not read local closures"))
    status, caps = api("/api/v1/capabilities")
    assert status == 200 and caps["mode"] == "planner"
    assert not caps["localClosureReview"] and caps["onlineLookups"]
    assert api(planner_server.LOCAL_CLOSURES)[0] == 404
    assert api(planner_server.LOCAL_STATUS)[0] == 404
