# RouteShield NER: model evidence and next steps

## Recommendation

**Keep the current rainfall model as a retrospective, Shillong-specific benchmark. Keep landslide estimates as exploratory evidence, not as a warning or route-clearance model.** A fresh field dataset and stronger validation are more useful here than simply adding model complexity. No application model was replaced.

## What was reproduced

| Task | Chronological test | Benchmark comparison | Interpretation |
|---|---:|---|---|
| Shillong ≥10 mm ERA5 daily wet-day event | 1,096 days, 297 positive (2023–2025) | Brier 0.117145 versus train-only monthly climatology 0.141199; difference −0.024054 (95% paired 14-day calendar-block interval −0.033167 to −0.015630); AP 0.7513 versus 0.5826 | Evidence of retrospective skill at one ERA5 grid location. Not a prospective forecast, road-weather warning, or truck ETA result. |
| Landslide catalog report, not all actual landslides | 8,772 cell-days, 23 positive (2015–2016; 15 in 2015, 8 in 2016, 8 of 12 cells have positives) | Rain-bin Brier 0.00260751 versus pooled monthly 0.00261024; difference −0.00000273 (95% paired block interval −0.00001517 to +0.00000858) | No clear improvement. The low raw Brier scores are dominated by non-report days, not evidence of useful alerts. |

### New exploratory robustness check

Fit an additional location-specific seasonal baseline: take each cell's 2007–2014 calendar-month report rate, shrunk toward that month's pooled training rate using a fixed 50-cell-day prior. The weight matches the existing rain-bin prior convention and was not tuned on the holdout. Both predictions use the identical 2015–2016 holdout and the original rainfall bins. Preserve all cells together when resampling consecutive calendar days.

| Model/reference | Brier ↓ | Average precision ↑ | Catalog reports captured among top 438 of 8,772 cell-days |
|---|---:|---:|---:|
| Rainfall bins | 0.002607511 | 0.00793 | 4.0 of 23 (17.4% recall; 0.91% precision) |
| Pooled calendar month | 0.002610238 | 0.00585 | 3.53 of 23 (15.4%; 0.81%) |
| Cell × calendar month | 0.002604845 | 0.01172 | 5.2 of 23 (22.6%; 1.19%) |

Rain-bin minus cell-month Brier difference: **+2.67 × 10⁻⁶**, 95% paired calendar-block interval **[−1.53 × 10⁻⁵, +2.13 × 10⁻⁵]**. The local climatology was numerically better but uncertainty spans no difference. The descriptive 5% review budget was applied to scores ranked across the completed holdout, with ties averaged. Fractional captures are expectations under uniform tie-breaking, not observed fractions of a report. This is a post-hoc robustness check on an already-inspected holdout, not independent confirmation or a live threshold. Neither alternative supports warning or clearance claims.

## Leakage and coverage audit

- **Rainfall:** The model uses the target calendar day’s season terms and preceding rainfall only. Scaling, fitting, and reference rates use pre-2023 data. The ERA5 archive is reanalysis; this does not show those inputs would be available to the decision maker at forecast issuance or with the same precision. The shipped full-period interactive fit includes 2023–2025 and does not earn the frozen model's test scores.
- **Landslides:** The rain bins use the preceding 24 hours and the 48 hours before those, not target-day rain. The 12 high-report cells were chosen using pre-2015 labels. This avoids using test labels for selection but means extrapolating to other places is unsupported. A zero label means no **catalog report**, not a verified absence of landslides. Coordinates and dates are approximate; weather/label alignment within a day and reporting completeness were not independently verified. Leave-one-cell-out checks are within this selected study population, not random spatial validation.
- **Trip experiments:** The rain classes are observed reanalysis-derived labels, while the holds, speed profiles, inspection probabilities, and delivery outcomes are modeled. The static 2026 LHASA raster may be used as a fixed spatial sensitivity layer, not as a time-current input for a 2023–2025 backtest. There is no measured fleet ETA, delay calibration, or route-open ground truth. Figures for different corridor-days reuse rainfall days, so the day, not each corridor-day, is the resampling unit.

## Strongest next work for the paper

1. **Measure what the app actually promises.** Predefine corridor selection and evaluation before collecting new results. With approval and opt-in, log dispatch time, actual arrival, coarse route/corridor ID, weather issuance and validity, and labeled stops or diversions, without publishing vehicle/driver identities or raw traces. Compare the road-speed reference with the freight model and report absolute errors, bias, tail error, and missing-data coverage on the same trips. Hold back a later time period and entire corridors where feasible. Keep subjective alert decisions and reviews out of the ground truth unless independently verified.
2. **Verify forecast inputs as issued before training a new model.** Record issue time, valid time, retrieval time and latency. Benchmark against simple climatology and route-class priors on locked chronological splits. For retrospective weather inputs, identify and verify matching model/lead-time coverage in the [Open-Meteo Single Runs archive](https://open-meteo.com/en/docs/single-runs-api), or retain primary forecasts as issued prospectively. Reanalysis labels can still be held-out verification, clearly distinct from predictor inputs.
3. **Strengthen rare-event labels before fitting anything bigger.** Check source access and terms for [GSI’s field-validated inventory](https://bhusanket.gsi.gov.in/) and [NRSC/ISRO’s Landslide Atlas of India](https://www.isro.gov.in/Landslide_Atlas_India.html). These are candidate sources, not records used in this study. Audit timestamp precision, geographic resolution, deduplication with the [NASA catalog](https://data.nasa.gov/dataset/global-landslide-catalog-export), and whether they document confirmed events, closures, or only susceptibility. Where absences cannot be verified, keep reporting bias explicit rather than counting every blank as a confirmed negative. Compare any next model to location-specific seasonality and report average precision, calibration, false alert workload, recall at a prespecified budget, and confidence intervals before considering live warnings.
4. **Frame the submission as what is proven:** a reproducible weather-and-road planning prototype, one validated retrospective rainfall benchmark, and a candid negative landslide result. Submit only after the supervisor has checked the claims and target venue’s formatting, authorship and data-access requirements. The improvements do not guarantee approval.

## Reproduce locally

From the recovered project's backend: `python -B -m tools.paper_scores` and `python -B -m tools.paper_diagnostics`. For the new check: `python -B landslide_stress.py --backend /path/to/RouteShield/backend`. The packaged script uses the original standard-library modules; it does not retrain production artifacts or fetch external data. The accompanying JSON identifies the two landslide input SHA-256 hashes and all scores.
