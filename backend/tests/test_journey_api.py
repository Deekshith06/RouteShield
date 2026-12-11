import httpx
import asyncio

from ner.main import app


def test_integrated_planner_without_graph_queries():
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            page = await client.get("/planner/")
            assert page.status_code == 200 and "Compare journeys" in page.text
            assert (await client.get("/planner/app.js")).status_code == 200
            atlas = await client.get("/api/v1/dispatch/pilot")
            assert atlas.headers["x-routeshield-gis"] == "available"
            assert len(atlas.json()["pilots"]) == 12
            assert (await client.get("/api/v1/research")).json()["test_days"] == 1096
            assert "Civil Hospital Shillong" in (await client.get("/api/v1/places")).json()
            assert (await client.get("/api/v1/dispatch/map")).json()["labels"]
            trip=await client.post("/api/v1/directions",json={"origin":"Civil Hospital Shillong","destination":"Jail Road"})
            assert trip.status_code==200 and trip.json()["routes"][0]["km"]>0
            assert (await client.post("/api/v1/directions",json={"origin":"Unknown","destination":"GS Road"})).status_code==422
            path = "/api/v1/journeys/compare"
            assert (await client.post(path, json={"routes": []})).status_code == 422
            route = dict(name="Imported route", drive=120, toll=5, stop=0, hold=0, chance=0,
                         weather=0, closed=False, qualifies=False)
            settings = dict(routes=[route], crew=1, deadline=120, limit=420, rest=60, beta=1)
            result = await client.post(path, json=settings)
            assert result.status_code == 200
            assert result.json()["routes"][0]["score"] == 130

    asyncio.run(check())
