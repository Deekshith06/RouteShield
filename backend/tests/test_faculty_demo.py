from unittest.mock import patch

import pytest

from ner import wide_map


def test_offline_faculty_demo_uses_real_regional_roads_without_providers(monkeypatch):
    monkeypatch.setattr(wide_map.Service, "offline_demo", True)
    with patch.object(wide_map.Service, "read", side_effect=AssertionError("Unexpected provider lookup")):
        for city in ("Guwahati", "Shillong"):
            places = wide_map.places({"q": city})
            assert any(p["label"].startswith(city + ",") and p["source"] == "GeoNames" for p in places["matches"])
        trip = {"from": [91.75394, 26.180598], "to": [91.883, 25.578]}
        normal = wide_map.directions(trip)
        assert normal["engine"] == "regional"
        assert len(normal["routes"]) >= 2
        assert all(90 < r["km"] < 110 and r["geometry"] for r in normal["routes"])
        assert all(r["conditions"]["mappedRoads"] is None and not r["conditions"]["weatherSamples"] for r in normal["routes"])
        assert "live forecasts and road access are not checked" in normal["routingNote"]
        blocked_way = 977963755
        assert blocked_way in normal["routes"][0]["wayIds"]
        detour = wide_map.directions({**trip, "avoidWays": [blocked_way]})
        assert all(blocked_way not in r["wayIds"] and r["km"] > normal["routes"][0]["km"] for r in detour["routes"])
        with pytest.raises(ValueError, match="inside the Northeast road network"):
            wide_map.directions({"from": [77.2, 28.6], "to": [72.8, 19.1]})
