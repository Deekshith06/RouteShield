# Northeast freight routing

## Faculty walkthrough

Open the main map, search for Guwahati and Shillong and choose the matching cities. To reproduce the same road entrances used in the routing checks, enter `26.180598, 91.75394` and `25.578, 91.883`. City names may resolve to different entrances.

1. Inspect the freight estimate, planned rests, and numbered weather checkpoints. Set the truck height and gross weight. The displayed kilometres with recorded height and weight limits show where the input could be checked.
2. Under **Compare a possible hold**, select the faster route. Enter a wait longer than the displayed tie point. The recommendation changes when the other eligible route becomes quicker. This is an assumed hold.
3. Clear the hold and open **Test a road closure**. On the example route, choose the NH6 section with OSM ID `977963755`. The planner excludes that entire mapped way and searches again. The scenario panel compares distance and driving time with the original. Restore the original search to clear it.
4. **Record an actual trip** saves both estimates at departure on the driver's device with their agreement. After arrival, use **Trip records** to enter the observed arrival and whether the driver followed the route. The CSV includes elapsed minutes and both absolute errors. The app keeps route-change cases in the export and excludes them from paired accuracy results. Demonstration observations belong in a separate browser profile.

## Coverage and interpretation

The main map uses a SQLite graph built from the Northeast extract and highways across northern West Bengal. A* searches 1,163,589 road segments between 1,061,197 vertices on 328,563 OSM ways. A second search discourages shared edges to find an alternative. Reported travel times exclude this search penalty. The graph uses known one-way and access tags, supported via-node turn rules and parsed height and weight limits. Seven unsupported turn relations are recorded in the build metadata. Snap distances are shown for both endpoints. These are freight planning estimates.

The bundled November build has 355 segments with positive mapped height limits and zero with positive mapped loaded-gross-weight limits. The main Northeast extract header reports 27 November 2026; the Siliguri connector has no snapshot date in its header. Tagged distance means the relevant limit was explicitly recorded in the offline graph, not that current conditions have been inspected. Untagged distance is unknown. A small overlay applies only to the exact bundled extract hashes. It marks seven connected ways where the extracts explicitly record low clearance but no usable numeric height: one tunnel tagged directly and adjacent road ways at eight tagged crossing nodes. For legacy graphs with combined segments, the review indicator conservatively marks the whole way. It does not create an assumed height or mark the road closed. An optional rebuild also records where tags require manual review (for example directional/conditional dimensions, axle loads or weight-rating rather than actual loaded weight); it does not derive limits from road class, structure type or a missing tag. The loaded-weight rule is exercised in controlled regression tests but there is no basis for certifying a particular truck. Verify restrictions, clearances, road condition and seasonal openings independently. Optional out-of-region directions use the online car router. Regional vehicle settings and road exclusions require local coverage.

Estimated checkpoint passage includes configured crew rests and the declared midpoint stop. The forecast allowance uses five distance-based sections. A regional search can increase the traversal time on sampled segments where forecast precipitation, snow or gusts trigger the experimental slowdown. New paths get their own forecast checks before comparison. Weather exposure between samples and the relationship between weather and actual truck speed remain uncertain. The rain and landslide models have their own geographic coverage and held-out evaluations. [Observed datasets](OBSERVED_DATA.md)

Regional access updates query OSM way IDs on the actual path. If truck inputs are provided, explicit numeric way tags can also flag an over-height or over-weight vehicle. A query returning tags does not establish dimensional limits for every road or confirm current access. The interface reports how many ways returned usable recent tags. After a failed or partial update, a previously observed restriction keeps the affected route under review for up to 24 hours from its observation timestamp. It can trigger a detour. A fresh mapped access update can clear the flag immediately. OSM snapshots at least one hour old contribute only historical restrictions. Missing or expired observations leave current status unknown. Observation history lives in the running server process and is cleared on restart. These time windows control evidence freshness and are independent of actual closure duration.

Outside the region, current access checks match adjacent vertices around five checkpoints. On the optional PostGIS service, a verified, unexpired blockage sharing a road segment can trigger a detour around a uniquely identified OSM way. The standalone launcher has no field-report database.

For a route inside the region, the basic place index, road search, directions, crew calculations and **offline highway map** run locally. Detailed street tiles, online address search, current weather, earthquakes and OSM updates use their respective providers. Foreground GPS can trim the travelled line and offer a new route from a recent off-route fix. A physical phone and a consenting driver are still needed for the field evaluation.

## Data and rebuild

The prepared database is `backend/ner/ner_roads.sqlite`. Its `meta` table contains the input hashes, coverage geometry, counts and attribution. Rebuilds also record each input header timestamp (where available) and mapped limit counts. [OSM height tags](https://wiki.openstreetmap.org/wiki/Key:maxheight) · [OSM actual weight tags](https://wiki.openstreetmap.org/wiki/Key:maxweight) · [OSM weight-rating tags](https://wiki.openstreetmap.org/wiki/Key:maxweightrating) OpenStreetMap data and the derived road database are available under ODbL 1.0. [OpenStreetMap attribution and licence](https://www.openstreetmap.org/copyright)

The raw Northeast download, coverage boundary and extracted Siliguri connector are included under `datasets/`. The connector selects complete highway ways and associated turn restrictions from the eastern extract within 87.95–90.05° E and 26.20–27.38° N. The eastern file used for this build had publisher MD5 `5734afca3f22606fad3036710719c5b3`. [Northeast download](https://download.geofabrik.de/asia/india/north-eastern-zone.html) · [Eastern download](https://download.geofabrik.de/asia/india/eastern-zone.html)

From the project root, the rebuild commands use pyosmium. The built standalone app runs with standard Python.

```sh
uv run --with osmium python backend/tools/build_regional_roads.py datasets/north-eastern-zone.osm.pbf datasets/siliguri-connector.osm.pbf --extra-bounds 87.95 26.20 90.05 27.38
uv run --with osmium python backend/tools/build_regional_overview.py datasets/north-eastern-zone.osm.pbf datasets/siliguri-connector.osm.pbf --output frontend/public/assets/regional-highways.geojson
```

To regenerate the connector from an eastern-zone PBF, run `uv run --with osmium python backend/tools/clip_siliguri.py EAST.osm.pbf CONNECTOR.osm.pbf` with a new output path. Rebuild the frontend after changing the overview. Restart the local server after replacing the road database.
