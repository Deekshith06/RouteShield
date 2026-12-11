from ner.landslide import bucket,observations,published,train


def test_bundled_model_rebuilds_from_observations():
    assert train()==published()
    rows,sites=observations()
    assert len(sites)==12
    assert len(rows)==len({(date,lat,lon) for date,_,_,_,lat,lon in rows})
    assert sum(r[3] for r in rows if r[0]>="2015")==23


def test_exposure_band_and_forecast_coverage():
    from datetime import datetime,timezone
    from ner.corridor import conditions
    card=published()
    assert 0<=card["ranks"][bucket(card,3,12)]<=1
    now=datetime(2026,11,27,10,tzinfo=timezone.utc)
    hour=int(now.timestamp())
    # Local midnights for the three preceding days and the passage day.
    midnight=int(datetime(2026,11,26,18,30,tzinfo=timezone.utc).timestamp())
    forecast=dict(latitude=26.25,longitude=91.75,hourly=dict(time=[hour,hour+3600],precipitation=[0,0],
        snowfall=[0,0],wind_gusts_10m=[2,2]),daily=dict(time=[midnight-86400*i for i in (3,2,1,0)],
        precipitation_sum=[2,4,8,100]))
    result=conditions([[91.75,26.25],[91.76,26.26]],20,lambda _: [forecast]*5,lambda _: {},now)
    assert result["landslideCovered"]==5
    assert all(s["rank"]==round(100*card["ranks"][bucket(card,8,6)]) for s in result["landslideChecks"])
    assert len(result["landslideChecks"])==5
