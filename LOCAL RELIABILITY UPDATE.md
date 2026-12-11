# RouteShield NER: Local reliability update

Use **Open RouteShield.cmd** (installed Windows copy) or **Start RouteShield.cmd**
(from the project). The regular planner and **Local closure desk** run without
Docker. The **Faculty Demo** remains a separate, read-only, offline teaching
mode; it does not use personal review records.

## What to show

1. In the route planner, pick **Shillong → Sutnga**. Expand **Live checks and
   data coverage** separately from the arrival estimate. Downloaded roads can
   still route when live providers are down. Source, timestamps and missing
   forecast checkpoints show what was actually available.
2. Open truck details and compare the reported mapped limits against the length
   with no numeric limit in the snapshot. Missing tags, unsupported conditions,
   and temporary restrictions are not clearance. Even fresh answers from
   OpenStreetMap do not verify the road on the ground.
3. To demonstrate detouring without recording anything as real, use **Test a
   road closure** in the planner. For the review lifecycle in a classroom or
   test install, use a **separate** local state directory. Label sample evidence
   explicitly as simulated. A pending report is a warning; confirming it
   excludes its exact downloaded OSM way. Replan or refresh to see the detour.
   Resolve it to remove the exclusion. A review expires in 1–72 hours; it is
   not treated as an official notice or proof that a road reopened.

## Data behavior

- **Weather:** Open-Meteo Best Match is the default. The app can try NOAA GFS
  through Open-Meteo when expected passage times are missing. These two
  datasets are not independent during an Open-Meteo outage. A last successful
  matching forecast can be displayed as stale after an outage; the stale
  forecast does not adjust the ETA, train a model, or count toward current
  coverage. Only dated data for the relevant passage time qualifies.
- **Independent weather option:** The server can use MET Norway
  Locationforecast with a real project contact in
  `ROUTESHIELD_MET_USER_AGENT`, following [its usage terms](https://docs.api.met.no/doc/TermsOfService).
  It is not enabled by default and may supply fewer weather fields. Do not
  insert personal contact details unless authorized for use.
- **Local reports:** Windows stores the SQLite closure log and weather cache in
  `%LOCALAPPDATA%\RouteShield` by default. On Linux the log uses
  `${XDG_STATE_HOME:-$HOME/.local/state}/routeshield` and the cache uses
  `${XDG_CACHE_HOME:-$HOME/.cache}/RouteShield`. Set `ROUTESHIELD_STATE_DIR`
  and `ROUTESHIELD_WEATHER_CACHE` before launch for an isolated test. The
  source project does not include review records or caches. The closure
  desk is for someone at this computer, not an authority or a public feed.
  Expired unresolved records on a route are flagged for seven days; the
  history remains in the desk. An active exclusion applies to the full
  downloaded OSM way, not just one set of coordinates.
- **Rechecking:** The route finder will not ignore known active local
  exclusions by switching to the online routing engine. The closure revision
  is checked before GPS starts and periodically during navigation. Manually
  resolve old reports only with appropriate evidence, then refresh the route.

The planner is a school project, not a substitute for official restrictions,
driver judgment or roadside checks. Keep downloaded map data current and only
record real closures when you have evidence for the specific road.

Public references for independent checking include the [East Jaintia Hills
District Administration](https://eastjaintiahills.gov.in/),
[Meghalaya Government Portal](https://meghalaya.gov.in/index.php/press/content/51900)
(example of a dated district police notice, not a route closure),
and [IMD's Assam and Meghalaya warnings](https://mausam.imd.gov.in/imd_latest/contents/subdivisionwise-warning_mc.php?id=6).
No manually verified limits or confirmed closures for Shillong → Sutnga are
preloaded. Neither an empty desk nor an advisory for a broad area shows that
an individual road is passable.
