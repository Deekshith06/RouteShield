# Capstone submission and viva

## Submission form

| Field | Entry |
|---|---|
| Project title | AI-Powered Logistics Intelligence Platform for North Eastern India |
| Continuation | Select **Yes** and **1 semester** if your approved capstone continues into Semester 8. Select **No** if your registration ends this semester. |
| Interdisciplinary | **Yes**. Computer Science and Geoinformatics / Transportation Engineering. Choose **Civil Engineering** if the form only offers standard branches. |
| Current technology readiness | **TRL 2** for a formulated design. Use **TRL 3** when you can document an experimental proof of concept for the critical functions, such as a real corridor import, paired route calculation and an offline report that changes the route. |
| Primary SDGs | **9** Industry, Innovation and Infrastructure. **11** Sustainable Cities and Communities. **13** Climate Action. Include **3** Good Health and Well-being if medical supply continuity is an explicit assessment objective. |

### Brief description

This software platform helps plan essential deliveries across North Eastern India during monsoon disruptions. It combines OpenStreetMap roads, NASA SRTM terrain, and Open-Meteo precipitation to score road exposure and compare standard and risk-weighted routes. A GIS dashboard displays corridor status and simulated fleet alerts. A mobile PWA saves geotagged field reports offline and uploads them when connectivity returns.

### Expected outcomes

1. **Risk-weighted routing.** A directed road graph and FastAPI service that return the two route alternatives as GeoJSON, including ETA, distance, and bypassed high-risk segments. Measure warm p95 latency on imported NER corridors against a one-second target.
2. **Landslide report exposure.** The pipeline fits antecedent rainfall bands against NASA catalog report days and evaluates the estimates on later years. SRTM provides separate terrain metadata.
3. **Field incident reporting.** A mobile PWA that captures GPS or manual coordinates, severity, passability, and a locally compressed image. An IndexedDB outbox replays queued incidents safely when connectivity returns.
4. **Fleet and district monitoring.** An operations console that streams 25 simulated vehicles, emits 5 km geofence-entry alerts, and shows the share of mapped district road length with two-way access to a hub.

## System architecture and data ingestion

```mermaid
flowchart TB
    subgraph Inputs["External data"]
        OSM["OpenStreetMap roads"]
        DEM["NASA SRTMGL1"]
        Rain["Open-Meteo rainfall"]
        ADM["geoBoundaries ADM2"]
    end
    subgraph Ingest["Ingestion and inference"]
        Geo["OSMnx and DEM sampling"]
        Score["Observed landslide report frequency"]
        DB["PostGIS and graph revision"]
    end
    subgraph Operations["Application services"]
        Graph["A* routing snapshot"]
        Fleet["Fleet and geofencing"]
        API["FastAPI and vector tiles"]
    end
    Dashboard["Operations dashboard"]
    Field["Field-reporting PWA"]
    OSM --> Geo
    DEM --> Geo
    ADM --> Geo
    Geo --> DB
    Rain --> Score
    DB --> Score
    Score --> DB
    DB --> Graph
    DB --> API
    Graph --> Fleet
    Graph --> API
    Fleet -->|WebSocket| Dashboard
    API <-->|"Routes and incidents"| Dashboard
    Field -->|Incident submission| API
    API -->|Revision update| DB
```

## Offline-first synchronization

```mermaid
sequenceDiagram
    participant F as Field form
    participant D as IndexedDB outbox
    participant W as Page or service worker
    participant A as FastAPI
    participant P as PostGIS
    F->>D: Persist report UUID and photo Blob
    D-->>F: Show Pending Sync
    Note over W,D: Online event, retry timer, or Background Sync
    W->>D: Read pending reports
    W->>A: Submit report, UUID and photo
    A->>P: Match road and check UUID
    alt New UUID and valid submission
        P->>P: Commit incident and increment revision
        P-->>A: Receipt and match result
        A-->>W: Success receipt
        W->>D: Mark synced and release local photo
    else UUID already committed with identical content
        A-->>W: Return existing receipt
        W->>D: Mark synced
    else Network or transient server failure
        W->>D: Keep pending for retry
    else Permanent validation or conflict
        W->>D: Mark for correction
    end
```

## Two-minute technical pitch

During intense monsoon rainfall, one blocked road can delay medical supplies, fuel, and food grains between Guwahati, Shillong, Dimapur, and Imphal. Our project gives dispatchers a way to see where that risk concentrates, compare route options, and respond when engineers report damage from the field.

The optional GIS pipeline joins OSM roads with terrain metadata. Rainfall exposure ranks come from a model fitted to catalog entries in twelve selected grid cells. Segment-level road failure and delay probabilities remain unvalidated.

The routing service runs A* twice. The first search minimizes estimated travel time. The second adds a penalty that grows with the square of the hazard score. Both exclude effective closures. The dashboard shows ETA, distance, and the high-risk roads bypassed, so an operator can see the trade-off rather than getting a black-box instruction.

The second part is the mobile field workflow. An engineer can use GPS or drop a pin, record whether a road is blocked or reduced to one lane, and attach a photo without connectivity. The report is stored locally and submitted with a unique ID when connectivity returns. A matched report can affect routing after review and during its verification window. Simulated trucks respond on subsequent updates.

Computer science contributes model inference, graph algorithms, and resilient synchronization. Civil engineering and geoinformatics contribute the terrain interpretation and field validation. We evaluate the prototype through real-corridor route timing, closure replay, and an offline-to-online reporting demonstration.

## Ten viva questions and answers

| Question | Answer |
|---|---|
| 1. How did you choose the penalty and what does it imply? | The three aversion settings use alpha values 1, 4 and 12. At risk 0.7, their multipliers are 1.49, 2.96 and 6.88. Operational tuning needs historic closure replay and a detour-time versus hazard-exposure curve. Closure exclusion applies to all settings. |
| 2. Why is A* admissible with live edge weights? | Divide WGS84 geodesic distance to target by the global speed cap. Every traversable road path is at least that straight-line distance, and the risk penalty only increases traversal cost. Closed edges are removed. The route calculation uses one consistent graph revision. |
| 3. When would Contraction Hierarchies beat your implementation? | A* uses a heap and explores only the part of the graph admitted by the heuristic. Its worst case is comparable to Dijkstra and may visit most of the network. Contraction Hierarchies can drastically reduce query time on stable metrics. Rapid changes to weights or closures require recustomization or shortcut repair. Customizable Contraction Hierarchies are a sensible benchmark at larger scale. |
| 4. Can a 30 m DEM tell you the gradient of a highway or retaining wall? | It measures terrain elevation at approximately 30 m sampling and can miss engineered features. We use the 90th percentile of sampled terrain slopes as an exposure feature. A road-grade study would require surveyed road elevations or higher-resolution terrain and engineering records. |
| 5. How is the landslide target defined? | A positive means a NASA landslide catalog entry in the cell on that calendar day. A zero means no entry. See OBSERVED_DATA.md for selection and temporal evaluation. |
| 6. How do you separate flood risk from landslide risk? | The prototype outputs a composite hazard score. A dedicated flood model would use drainage area, height above the nearest drainage, river stage, and flood history. Landslide calibration needs historical failures, lithology, cut-slope conditions and antecedent moisture. A benchmark should report separate hazard performance. |
| 7. How do you handle stale or spatially coarse rainfall? | The model maps road midpoints to weather query cells and records the update time. Old data become unscored and receive a conservative penalty. The UI distinguishes those edges. Mountain convection and orographic variation limit any single coarse precipitation grid. |
| 8. How do you prevent duplicate reports or conflicting closures? | The device saves the UUID before upload. The server binds that UUID to a payload hash and returns the same receipt on identical replay. A different payload returns a conflict. Independent reports are retained, and a verified matched report can affect routing for six hours or until it is resolved. A separate administrative block can remain. |
| 9. How do the geofence and district score differ? | A geofence is vehicle-to-road distance measured in a regional metric projection with a 5 km entry threshold. District connectivity is the share of mapped road length that belongs to an open, strongly connected component containing a hub. They answer different operational questions. |
| 10. How would you demonstrate feasibility and measure performance? | Import real geography, compare paired routes, submit a matched closure offline, reconnect, and verify the graph revision and route response. Benchmark cold and warm API p95 on several corridor pairs and report training metrics separately. Test closure-induced disconnects and GPS matching using known map locations. |
