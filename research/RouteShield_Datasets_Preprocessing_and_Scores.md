# RouteShield NER: datasets, preprocessing, models, and evaluation scores

The paper evaluates **two main fitted prediction methods**: Shillong wet-day logistic regression and a rainfall-band model for landslide **reports**. It also scores a separate geographic historical-frequency model. The OpenStreetMap road graph, A* routing, crew rules, and scenario replay are a different part of the project. We did not train a truck ETA model on actual truck trips.

## Download and reference links

A live source can change. Use the archived project files or the data embedded in the evaluation notebook to reproduce the reported numbers rather than replacing them with today's downloads. Paths below are relative to the extracted RouteShield project.

| Source | Download/reference | Used for / saved project input |
|---|---|---|
| ECMWF ERA5 daily precipitation, served by Open-Meteo | [Shillong JSON request](https://archive-api.open-meteo.com/v1/archive?latitude=25.58&longitude=91.89&start_date=2015-01-01&end_date=2025-12-31&daily=precipitation_sum&models=era5&timezone=Asia%2FKolkata) · [Historical API documentation](https://open-meteo.com/en/docs/historical-weather-api) · [ERA5 paper](https://doi.org/10.1002/qj.3803) | Wet-day training and evaluation. Raw: `backend/ner/shillong_era5.json`; derived: `datasets/shillong_rainfall/train.csv` and `test.csv`. Requested point: 25.58°N, 91.89°E; returned ERA5 grid point: 25.5°N, 92°E. |
| NASA Global Landslide Catalog | [NASA dataset page and downloads](https://data.nasa.gov/dataset/global-landslide-catalog-export) · [Legacy CSV URL recorded by the project](https://data.nasa.gov/docs/legacy/Global_Landslide_Catalog_Export/Global_Landslide_Catalog_Export_rows.csv) · [Catalog methods paper](https://doi.org/10.1016/j.geomorph.2015.03.016) | Observed report labels; the 322-record geographic subset is `backend/ner/observations/nasa_landslides.csv`. If the legacy URL fails, use the catalog page or the archived project subset. |
| ERA5 for the 12 landslide cells | [Multi-site JSON request](https://archive-api.open-meteo.com/v1/archive?latitude=25.75,26.25,25.5,24.75,25.0,23.75,24.75,25.0,25.5,26.0,25.25,25.25&longitude=94.0,91.75,94.0,93.5,93.5,92.75,94.0,92.75,94.25,91.75,93.0,94.0&start_date=2006-12-29&end_date=2016-12-31&daily=precipitation_sum&models=era5&timezone=Asia%2FKolkata) | Prior rainfall matched to NASA reports. Archived request and responses: `backend/ner/observations/era5_landslide_sites.json.gz`. |
| GDIS disaster locations (Rosvold and Buhaug) | [Author replication page](https://www.prio.org/publications/12638) · [Harvard Dataverse](https://doi.org/10.7910/DVN/7UW1YK) (select `pend-gdis-1960-2018-disasterlocations-csv.zip`) | Historical annual cell frequencies: `datasets/gdis.zip`. |
| USGS earthquake catalog | [API download/query reference](https://earthquake.usgs.gov/fdsnws/event/1/) · [Project filter as CSV query](https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv&starttime=2000-01-01&endtime=2025-12-31T23%3A59%3A59&minmagnitude=4.5&minlatitude=6&maxlatitude=38&minlongitude=67&maxlongitude=98) | Historical earthquakes of magnitude 4.5 or above, 2000–2025. Snapshot: `datasets/quakes.csv`. |
| Extra ERA5 corridor rainfall | [12-site JSON request](https://archive-api.open-meteo.com/v1/archive?latitude=34.03,34.08,34.31,34.43,34.55,34.17,26.14,25.58,27.1,24.83,27.47,25.67&longitude=75.32,74.8,75.29,75.76,76.13,77.58,91.74,91.89,93.62,93.94,94.91,94.11&start_date=2015-01-01&end_date=2025-12-31&daily=precipitation_sum&models=era5&timezone=Asia%2FKolkata) | Monthly historical rain summaries along selected corridors, not an extra classifier. `datasets/corridor_daily_rain.json`. |
| OpenStreetMap roads | [Geofabrik Northeast download](https://download.geofabrik.de/asia/india/north-eastern-zone.html) · [Eastern download for the Siliguri connector](https://download.geofabrik.de/asia/india/eastern-zone.html) · [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) · [OSM attribution](https://www.openstreetmap.org/copyright) | PBFs in `datasets/` build the regional routing graph. The separate Shillong pilot uses the cached 6 November 2026 Overpass extract, `datasets/shillong_roads.json.gz`. |
| NASA LHASA hazard raster | [NASA LHASA documentation and archive references](https://github.com/nasa/lhasa) · [Dated 4 November 2026 GeoTIFF URL recorded by the project](https://portal.nccs.nasa.gov/datashare/landslides/nrt/hazard/tif/20261104T0000.tif) | Historical exposure layer only, not a training label. Shillong tile and metadata are in `datasets/nasa_shillong_tile.zst` and `datasets/hazard_tile_metadata.json`. Metadata identifies the exact tile if the original endpoint is unavailable. |
| GeoNames India place data | [Download index](https://download.geonames.org/export/dump/) · [India ZIP](https://download.geonames.org/export/dump/IN.zip) · [Admin codes](https://download.geonames.org/export/dump/admin1CodesASCII.txt) | Offline place search, not training. Processed place index: `backend/ner/india_places.sqlite`. |
| geoBoundaries ADM2 and optional NASA SRTMGL1 | [India ADM2 download metadata](https://www.geoboundaries.org/api/current/gbOpen/IND/ADM2/) · [OpenTopography API for SRTMGL1](https://portal.opentopography.org/apidocs/) | District attribution and optional terrain for the GIS configuration, not predictors in the two paper experiments. The exact district source, checksums and crop rule are in `backend/ner/observations/india_study_districts.source.json`. |

Live [Open-Meteo forecasts](https://open-meteo.com/en/docs), the [USGS weekly feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_week.geojson), and local closure reports are operating inputs, not training downloads. The assumed holds in the paper's dispatch replay are scenario parameters, not collected labels.

## How we preprocessed the data, and why

1. **Shillong rainfall.** Check daily dates are consecutive and totals are in mm; discard any feature/target window with unavailable, non-finite or negative rainfall. Use the first seven days to initialize history, not as labeled targets. The project defines a wet day as **at least 10 mm** for this experiment, not as an official warning threshold. Use annual sine/cosine and log-transformed prior-day rain, previous 3-day mean and previous 7-day mean. Calendar features represent season; lagged rain represents persistence, and the log compresses large values. Do not use rainfall on the prediction day as a feature. Standardize using only training means and standard deviations. Chronologically split **2015–2022 (2,915 training targets)** and **2023–2025 (1,096 test targets, 297 wet)** so the comparison holds out future dates rather than randomly mixing them. A separate release fit uses all 4,011 eligible days for later inference; it is not the fit used to report holdout scores.
2. **Landslide reports.** Keep reports in **23.2–26.65°N, 90.9–94.65°E**. Assign each report to the nearest quarter-degree cell and its catalog date. Choose the **12 cells with the most distinct report days in 2007–2014**, without looking at later labels. Collapse multiple reports in one cell-day to one positive. Join with the last complete prior-day rainfall and the sum from the two days before that; skip invalid weather windows. A zero means **no catalog report**, not proof there was no slide. Train on **2007–2014 (35,064 cell-days; 82 positives)** and test on **2015–2016 (8,772; 23 positives)**. The **40th, 70th, 85th and 95th percentiles**, from training only, make five bands per rainfall variable (25 combinations). Shrink each band's frequency toward the training-wide average with a prior weight of **50 cell-days** because some bands contain very few reports.
3. **Annual historical context.** Bin GDIS centroids and USGS epicenters to one-degree cells within 67–98°E and 6–38°N. Count each hazard type at most once per cell-year and include all **992** grid cells, including cells with no records. Estimate local frequencies and shrink with **five pseudo-years** at the pooled training rate. Hold out 2009–2018 for GDIS and 2020–2025 for USGS. Use the pooled training-region rate as the baseline. This evaluates catalog frequency, not a live alert or risk on a road.
4. **Roads and historical exposure.** Retain highway ways and routable links in the selected region, construct a directed graph with supported access, one-way and turn restrictions, and only use explicitly mapped supported truck limits. Missing tags remain unknown. The fixed LHASA raster is clipped to Shillong and sampled at road segment midpoints, weighted by segment length; missing coverage is reported separately. Neither roads nor LHASA are features in the wet-day and landslide-report experiments.

## Models, comparison counts, and scores

**Scoring:** Brier is mean squared probability error (**lower** is better). AP is average precision across ranked thresholds with ties grouped (**higher** is better). These are not interchangeable with percentage accuracy. Paired intervals used 5,000 samples of 14-day circular blocks so successive dates, and cells on the same date, stay together.

### Shillong wet day: 5 variants (4 fits + 1 baseline)

All four fits are L2-regularized logistic regression with different feature sets, not four different algorithm families.

| Variant | Test Brier ↓ | Test AP ↑ |
|---|---:|---:|
| Monthly training frequency baseline | 0.141199 | 0.582649 |
| Seasonal sine and cosine only | 0.135157 | 0.643908 |
| Previous-day rainfall only | 0.124674 | 0.715999 |
| Three lagged rainfall summaries only | 0.123196 | 0.720462 |
| Season + lagged rainfall, full model | **0.117145** | **0.751328** |

The full model reduced Brier loss by **17.04% relative to the monthly baseline**. Model minus baseline paired 95% interval: **−0.03317 to −0.01563**. This is one retrospective ERA5 grid-cell study, not an improvement in classification accuracy or validation of live forecasts.

### Landslide reports: 3 variants (1 fitted rainfall model + 2 seasonal references)

| Variant | Test Brier ↓ | Test AP ↑ | Expected reports found if reviewing the top 5% |
|---|---:|---:|---:|
| Smoothed rainfall-band model | 0.00260751 | 0.007931 | 4.00 of 23 |
| Pooled monthly frequency baseline | 0.00261024 | 0.005845 | 3.53 of 23 |
| Smoothed cell-by-month frequency, exploratory | **0.00260484** | **0.011721** | 5.20 of 23 |

The rainfall model did **not reliably outperform** the seasonal references. Against the stronger cell-by-month reference, the paired interval crossed zero (about **−1.53 × 10⁻⁵ to +2.13 × 10⁻⁵**). No operational alert threshold was validated. A separate holdout of each cell plus later dates scored **0.00260927 Brier / 0.007780 AP** for the rainfall model versus **0.00261176 / 0.004581** for the pooled monthly baseline; this is a robustness check, not another model family.

### Annual catalog frequency: 2 estimators per hazard

| Catalog / event | Local smoothed Brier ↓ | Pooled baseline Brier ↓ |
|---|---:|---:|
| GDIS drought | 0.018419 | 0.018589 |
| GDIS earthquake | 0.009399 | 0.009625 |
| GDIS extreme temperature | 0.011172 | 0.012712 |
| GDIS flood | 0.053702 | 0.063176 |
| GDIS landslide | 0.006931 | 0.007229 |
| GDIS dry mass movement | 0.000303 | 0.000302 |
| GDIS storm | 0.019107 | 0.022059 |
| USGS M4.5+ earthquake | 0.061453 | 0.087153 |

### Separate routing experiment: 5 policies, not trained ETA models

Same 12 route pairs and 1,096 historical wet/dry dates (13,152 corridor-days). Holds, inspection probability and deadline were specified in the experiment.

| Decision policy | Mean elapsed, min | Mean late, min | Modeled on-time |
|---|---:|---:|---:|
| Nominal fastest | 9.065 | 0.000 | 100.00% |
| Least exposure (upper bound) | 11.199 | 2.454 | 97.50% |
| Fixed mean holds | 13.750 | 4.888 | 95.00% |
| Fixed weather hold | 11.933 | 3.638 | 96.25% |
| Rainfall-model replay | 8.872 | 0.151 | 99.84% |

These are modeled decisions, not measured freight arrival accuracy. The controlled NH6 road exclusion independently changed modeled Guwahati–Shillong driving from **94.76 km / 149 min** to **161.65 km / 302 min**. That validates the planner's response to an exclusion, not the accuracy of either ETA.

## Reproduce

Run all cells in the `RouteShield_NER_Evaluation.ipynb` sent in this chat. The notebook contains the locked model inputs and displays the reproduced results. The regional graph is separate and is only required to re-run the graph experiments instead of viewing their recorded outputs.
