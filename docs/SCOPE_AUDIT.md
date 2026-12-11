# Main app scope audit · 25 November 2026

This dated audit describes the earlier Shillong pilot. See [the current regional build](REGIONAL_ROUTING.md) for the main map.

Compared with the continuation handoff, the initial faculty blueprint and the later delivery-planning requirements.

| Requirement | Current implementation and evidence gap |
|---|---|
| Enter start and destination | Offline street-name autocomplete, latitude/longitude and map pin placement. Search covers the bounded Shillong extract. Names resolve to representative nodes on the named street. Coordinates snap to a graph node within 350 m. Full postal address search and other regions require additional geocoding and road data. |
| Compute candidate routes | Dijkstra on directed edges at request time. The second search penalizes edges shared with the first path. Identical results produce a single candidate. The method makes no guarantee of finding every possible alternative. |
| Hazard and delivery trade-offs | Route-length-weighted LHASA exposure, missing-coverage bounds, deadline score, closures, crew rotation, toll, inspection, and optional personal stops. Holds are assigned to a trip midpoint under the simplified event policy. |
| Dataset and training | Final lightweight regional precipitation fit uses all 4,011 usable targets in the packaged archive. Seven initial days supply history. A separate model provides the chronological holdout results. Road geometry and external LHASA values feed the routing system directly. Observed truck trips, road closures and inspection labels are still needed for validating real-world ETA and delay prediction. |
| Paper experiments | Reproducible twelve-trip benchmark, five selectors, timing and lateness outputs. Data covers one weather grid cell and one hazard snapshot. Broader spatial/temporal validation, field comparisons and crew/hold interaction ablations remain research work. |
| Other original ideas | The full-stack regional console and field reporter remain separate. Essential-service reachability, independently verified truck restrictions, live traffic, multiple hazard dates and testing across the wider Northeast remain extensions. No deployment requested. |

The general map search uses neutral operational defaults. Two nearby routes may have identical rounded moving times. The time model starts from assumed road-class speeds, and a rain probability only affects a route when a conditional weather hold is configured. Gains on simulated trips cannot establish observed delivery accuracy or paper acceptance.
