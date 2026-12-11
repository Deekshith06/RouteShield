import sqlite3
from unittest.mock import patch

import pytest

from ner import wide_map
from ner.regional_routes import Search, regional_directions


def test_weight_height_and_scenario_preserve_the_longer_legal_path():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE node(id INTEGER PRIMARY KEY,x INTEGER,y INTEGER);
        INSERT INTO node VALUES(1,0,0),(2,10,0),(3,20,0);
        CREATE TABLE edge(id INTEGER PRIMARY KEY,way,metres,seconds,h,w,a,b,f,r);
        INSERT INTO edge VALUES(1,10,1,1,420,1000,1,3,1,0),
                               (2,11,1,2,0,0,1,2,1,0),(3,12,1,2,0,0,2,3,1,0);
        CREATE TABLE turn(v,src,dst,kind);
    """)
    for height,weight,blocked,expected in (
        (400, 1000, set(), [1]), (421, 1000, set(), [2,3]),
        (400, 1001, set(), [2,3]), (400, 1000, {10}, [2,3]),
        (400, 1000, {10,12}, []),
    ):
        result=Search(db,height,weight,blocked).path(1,3,[.00002,0])
        assert [edge for edge,_ in result]==expected
    db.execute("UPDATE edge SET seconds=3.5 WHERE id=1")
    wet=Search(db,400,1000,set()).path(1,3,[.00002,0],weather_factors={1:.30})
    assert [edge for edge,_ in wet]==[2,3]
    db.close()


def test_real_cross_state_route_excludes_selected_osm_way():
    a,b=[91.75394,26.180598],[91.883,25.578]
    result=regional_directions(a,b)
    chosen=result["routes"][0]
    assert 75<chosen["km"]<140 and len(result["routes"])>1
    section=max(chosen["steps"],key=lambda s:s["metres"])["wayId"]
    detour=regional_directions(a,b,blocked_way_ids=[section])
    assert all(section not in r["wayIds"] for r in detour["routes"])
    assert detour["routes"][0]["geometry"]!=chosen["geometry"]


def test_rain_on_shortcut_changes_graph_search_and_candidates_get_their_own_forecasts():
    a,b=[91.75394,26.180598],[91.883,25.578]
    # Replay an explicitly injected weather scenario on the downloaded roads.
    def wet(points, minutes, *args, **kwargs):
        return {"checkpoints":[], "weatherSamples":[{"at":f,"factor":.30} for f in (.1,.3,.5,.7,.9)]}
    with patch.object(wide_map,"conditions",side_effect=wet) as forecast, patch.object(
        wide_map.regional_access,"check",return_value=({},{},0,0)
    ):
        result=wide_map.directions({"from":a,"to":b})
    assert "forecast-weighted" in result["routingNote"].lower()
    assert forecast.call_count==len(result["routes"])
    assert all("_spans" not in r for r in result["routes"])
    assert len(result["routes"])==len({tuple(map(tuple,r["geometry"])) for r in result["routes"]})


def test_schedule_moves_passage_after_stop_and_driver_rest():
    schedule=dict(crew=1,limit=60,rest=30,stop=120)
    assert wide_map.planned_passages(100,schedule)==[10,30,50,220,240]
    assert wide_map.planned_passages(100,{**schedule,"crew":2})==[10,30,50,190,210]


def test_mapped_restriction_triggers_one_new_search():
    point_a=[91.8,26.1]
    point_b=[91.9,26.2]
    calls=[]
    def graph(a,b,height,weight,blocked):
        calls.append(blocked)
        return {"routes":[{"drive":50,"geometry":[point_a,point_b]}]}
    with patch.object(wide_map,"regional_paths",graph), patch.object(wide_map,"conditions",return_value={"checkpoints":[point_a]}), patch.object(
        wide_map,"mapped_restriction_ways",side_effect=[{42:"Restricted bridge"},{}]
    ), patch.object(wide_map.router,"read",side_effect=AssertionError("must route locally")):
        result=wide_map.directions({"from":point_a,"to":point_b})
    assert calls==[(),(42,)] and result["engine"]=="regional"
    assert result["routes"][0]["conditions"]["mappedRoads"]==[]


@pytest.mark.parametrize("setting",[{"avoidWays":[1]},{"vehicle":{"heightM":3.8}},{"engine":"regional"}])
def test_outside_coverage_never_silently_drops_constraints(setting):
    with patch.object(wide_map,"regional_paths",return_value=None),patch.object(
        wide_map.router,"read",side_effect=AssertionError("external fallback bypassed constraint")
    ),pytest.raises(ValueError,match="regional coverage"):
        wide_map.directions({"from":[75,34],"to":[77,34],**setting})
