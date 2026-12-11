# RouteShield NER: data pipeline and research contribution

**Suggested placement:** Data and Study Design, then the end of the Introduction. This text is for the manuscript, not a claim that the chapter has already been replaced.

## Data pipeline

| Branch | Input → transformation → output |
|---|---|
| Wet-day model | ERA5 daily rainfall → valid days and lagged features → chronological training and holdout → wet-day probabilities and calibration |
| Landslide study | NASA reports + prior ERA5 rainfall → date and grid-cell join → training-only cell selection and rainfall bands → report probabilities versus seasonal baselines |
| Route planner | OSM + endpoints + truck settings → eligible road graph → candidate routes → weather, stops, rest and assumed holds → modeled ETA plus evidence gaps |
| Evaluation | Held-out predictions + archived labels → probability and ranking metrics; fixed routes + declared scenarios → elapsed, late and on-time metrics |

RouteShield NER uses separate data pipelines for route planning and retrospective model evaluation. For route planning, a dated OpenStreetMap extract for Northeast India and the Siliguri connector is converted into a directed road graph. The planner snaps the origin and destination to mapped roads, applies supported direction, turn, access and truck-limit rules, and compares eligible paths. A confirmed, matched closure excludes the road from the search. Weather and crew rules affect modeled elapsed time, while missing clearance or forecast evidence remains explicitly unknown. Historical hazard layers provide context; they do not certify that a road is open or supply measured delay.

For the Shillong wet-day experiment, daily ERA5 precipitation is checked for valid dates and units. Each valid day is labeled wet at 10 mm or more. Features are annual sine and cosine terms and log-transformed precipitation from the previous day and the preceding 3- and 7-day averages. The L2-regularized logistic model and its feature scaling are fitted on 2015–2022 targets; the monthly climatology baseline uses the same training years. Both are evaluated on 2023–2025 targets. For the landslide-report study, NASA Global Landslide Catalog records are matched by date and quarter-degree cell to prior ERA5 rainfall. Twelve cells are selected using report counts from the training years only. The rainfall-band model is fitted on 2007–2014 and evaluated on 2015–2016 against pooled monthly frequencies and an exploratory cell-by-month baseline. A zero denotes no catalog report, not proven absence of a landslide.

Held-out evaluation uses Brier loss for probability error, average precision for ranking, and paired 14-day calendar-block intervals for model–baseline differences. The rainfall analysis also checks feature ablation, calibration and performance by year. Dispatch is evaluated separately in a replay of identical candidate journeys under historical wet/dry labels and declared hold assumptions. Elapsed minutes, late minutes and modeled on-time probability measure behavior under those assumptions, not observed truck ETA error.

## Novelty claim suitable for the paper

RouteShield NER’s contribution is an **evidence-aware freight-planning workflow**, not a new routing algorithm or classifier. It separates three decisions that a single risk-adjusted ETA can obscure: whether a candidate remains eligible after known road restrictions; how weather, crew schedules and assumed holds alter travel time; and whether the available evidence supports an operational conclusion. A verified closure changes the graph search, a modeled delay changes time on an eligible route, and missing data leaves the result provisional. The evaluation combines geographically grounded route tests with temporal holdouts and explicit seasonal baselines so that the evidence supporting each output is independently inspectable.

**What the evidence supports:** The wet-day model lowered held-out Brier loss from 0.141199 to 0.117145 (17.04% relative improvement over monthly climatology). The landslide-report model did not reliably improve on seasonal baselines. The road-exclusion test demonstrated a detour, but there is no field validation of truck ETA, current road safety or operational landslide warnings.

**Data and method references:** Retain the manuscript’s numbered citations for [ERA5 (Hersbach et al.)](https://doi.org/10.1002/qj.3803), the [NASA Global Landslide Catalog](https://data.nasa.gov/dataset/global-landslide-catalog-export), [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) and [Geofabrik regional extracts](https://download.geofabrik.de/asia/india.html), and the evaluation and routing papers already in the bibliography. Renumber citations to match the final venue version.
