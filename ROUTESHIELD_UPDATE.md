# RouteShield NER: route evidence and design update

This release is for local use and supersedes the earlier full project ZIP. It includes a redesigned home page and route screen, with a map-led layout and a local map graphic derived from the bundled roads. No site was published.

## What changed

- Route ranking now describes a **modeled** result, not road clearance. Weather, road-access and vehicle-limit coverage appear next to the arrival estimate. An unchecked segment has unknown delay, not a zero delay prediction.
- Preview is separate from GPS navigation. Starting requires an acknowledgment that the estimate is not verified clearance. Known restrictions and hypothetical hold/closure scenarios cannot start navigation.
- Refreshing live checks keeps the current displayed result while the check runs. The server can reroute if it finds a new restriction. The UI does not turn an unavailable provider response into an all-clear.
- The regional live access checker requires a recent source timestamp before crediting a fresh OSM tag. Timeout, rate limit, partial data and offline mode can be distinguished. OSM coverage still cannot certify temporary closures or truck dimensions.
- The revised manuscript and verification files add a local seasonal landslide baseline and a fixed-budget sensitivity check. Rainfall and landslide model weights are unchanged. Historical hazard evidence is not a current alert, and the project does not claim measured truck ETA accuracy.

## Use locally

On an existing Windows installation, reopen the homepage with `Open RouteShield.cmd` in `RouteShield Local`. For a fresh copy, see `START HERE - Full Project.md`. No Docker is needed for the standalone route planner and research pages. Docker is needed only for the full local PostGIS console, field reporting and reviews.

The manuscript is an editable faculty-review draft. Verify author and affiliation details before submission. Nothing has been submitted.
