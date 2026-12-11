# RouteShield NER: faculty demo

RouteShield NER is a freight-planning capstone for Northeast India. This copy was recovered from the November 30 backup. The earlier Monday Demo and the original backup were not modified.

## Run it on Windows

1. Extract the whole ZIP to a normal folder. Do not run the launcher from inside the ZIP.
2. Open the `RouteShield` folder and double-click `Start Faculty Demo.cmd`. Python 3.10+ is required. The demo does not need Docker, npm, Python packages, an API key or an internet connection once downloaded.
3. Keep the command window open. In Edge or Chrome go to `http://127.0.0.1:8786/map`.

On macOS or Linux, run `python3 -m ner.planner_server --port 8786 --offline-demo` from `backend/` and open the same URL. If a server is already using port 8786, stop it first or change the port in the command and URL. For the original network-enabled mode, use `Start RouteShield.cmd` instead. If the browser cannot render the map, the route and journey results are still available in the side panel.

## Three-minute walkthrough

1. **Find a route.** Click **Load Guwahati → Shillong**. The app finds two alternatives on the downloaded OpenStreetMap graph (about 94.8 and 94.7 km; 149 and 153 modeled driving minutes at the documented entrances). These are route estimates, not measured arrivals.
2. **Explain a decision.** Under **Compare a possible hold**, add 60 minutes to the faster route and show how the recommendation changes. Clear the hold. Under **Test a road closure**, choose NH6 / OSM `977963755` and select **Find a detour**. The affected way is excluded from both new candidates. This is a scenario, not a live closure report.
3. **Show the real model evidence.** Open **Research**. The Shillong wet-day model uses historical ERA5 rainfall: 2,915 fit days, 1,096 held-out days, Brier score 0.1171 versus 0.1412 for monthly climatology (17.0% relative improvement; lower is better). The landslide model uses NASA catalog reports and ERA5 rainfall. Only 23 of 8,772 held-out cell-days had a catalog report; the apparent improvement is inconclusive. A missing report does not establish that no landslide occurred.

**What to say about limitations:** The demo combines measured/reanalysis inputs with modeled driving time, crew rules and assumed holds. We do not claim measured fleet ETA accuracy. Current forecasts, earthquakes and road-access checks are off in this demo. The optional PostGIS field-report system and physical GPS were not part of demo verification.

## Reproduce the checks

From `backend/`, run `python -m tools.demo_smoke` for the local HTTP and real-data routing check, and `python -m tools.paper_scores` for model scores and `python -m tools.paper_diagnostics` for the additional evaluation. These three commands use standard Python. See `docs/OBSERVED_DATA.md` and `docs/REGIONAL_ROUTING.md` for the sources, limitations and rebuild procedure. The recovered IEEE paper is in `presentation/` in the delivery ZIP.

The highest-value next step for a research extension is to collect consented, timestamped trips and compare the planner and baseline errors on the same journeys. For the landslide model, report uncertainty by area and time and seek independent validation before treating its output as operational advice.
