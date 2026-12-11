from unittest.mock import patch

import pytest

from ner import wide_map
from ner.corridor import conditions,freight_minutes
from ner.road_checks import mapped_restrictions
from datetime import datetime,timezone


def test_india_place_index_without_online_search():
    with patch.object(wide_map.geocoder, "read", side_effect=wide_map.ProviderError()):
        result = wide_map.places({"q": "Guwahati"})
    assert "India index" in result["notice"]
    assert any("Assam" in place["label"] and place["source"] == "GeoNames"
               for place in result["matches"])


def test_driving_units_and_snaps():
    points = [[91.75, 26.18], [91.88, 25.58]]
    reply = {"code": "Ok", "routes": [{"geometry": {"coordinates": points},
             "distance": 97440, "duration": 4320}],
             "waypoints": [{"location": p, "distance": 8.2} for p in points]}
    with patch.object(wide_map.router, "read", return_value=reply), patch.object(wide_map,"conditions",return_value={}):
        trip = wide_map.directions(dict(zip(("from", "to"), points), engine="online"))
    assert trip["routes"] == [{"km": 97.44, "drive": 98, "rawDrive":72, "conditions":{
        "mappedRoads":None, "roadAccessStatus":"unsupported"}, "geometry": points, "steps": [], "via": ""}]
    assert trip["snapped"][0]["metres"] == 8


@pytest.mark.parametrize("end", [[91, 26], [26, 91], [None, 26]])
def test_bad_endpoints_are_rejected_locally(end):
    with pytest.raises(ValueError):
        wide_map.directions({"from": [91, 26], "to": end})


def test_weather_and_disaster_evidence_stay_distinct_from_closures():
    now=datetime(2026,11,26,9,tzinfo=timezone.utc)
    hours=[int(now.timestamp())+3600*i for i in range(4)]
    hourly=dict(time=hours,precipitation=[8]*4,snowfall=[0]*4,wind_gusts_10m=[5]*4)
    quake={"geometry":{"coordinates":[75.1,34.01,10]},"properties":{"title":"Test quake"}}
    result=conditions([[75,34],[75.2,34]],120,lambda _: [{"hourly":hourly}]*5,
                      lambda _:dict(metadata=dict(generated=hours[0]*1000),features=[quake]),now)
    assert result["weatherMinutes"]==36 and len(result["weatherSamples"])==5
    assert result["quakeAlerts"]==["Test quake"] and result["coverage"]==0


def test_curves_slow_the_freight_profile():
    steps=[dict(distance=66,duration=4,geometry=dict(coordinates=[
        [75,34],[75.0003,34],[75.0003,34.0001],[75,34.0001]]))]*20
    assert freight_minutes(steps,1,1.32)>2


def test_road_restriction_needs_a_shared_segment():
    points=[[75,34],[75.01,34],[75.02,34]]
    def way(values):
        return {"elements":[{"id":42,"tags":{"name":"Bridge","hgv":"no"},
                "geometry":[dict(lon=x,lat=y) for x,y in values]}]}
    assert mapped_restrictions(points,[points[0]],lambda _:way(points[::-1]))==["Bridge"]
    assert mapped_restrictions(points,[points[0]],lambda _:way([[75,34],[75,34.01]]))==[]
    assert mapped_restrictions(points,[points[0]],lambda _:{"remark":"timeout","elements":[]}) is None
