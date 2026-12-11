# RouteShield NER: start here

This is the complete local capstone project. It includes the source code,
built website, downloaded regional roads and place names, model inputs,
the evaluation notebook, and the research draft. No earlier ZIP or patch
is needed. Nothing in the ZIP publishes a website.

## Run the website without Docker

1. Download the ZIP and **extract everything** to an ordinary folder.
2. Install Python **3.10 or later** if you do not already have it. Use
   [the official Python downloads page](https://www.python.org/downloads/).
3. Open the extracted `RouteShield` folder.
   - **Windows:** double-click **Start RouteShield.cmd**. Keep its window
     open.
   - **macOS/Linux:** open a terminal in that folder and run:
     ```bash
     cd backend
     python3 -B -m ner.planner_server --port 8786
     ```
4. On the **same computer**, open [RouteShield](http://127.0.0.1:8786/)
   in your browser. Click **Route planner**, then try **Guwahati → Shillong**.

The standard planner, local closure desk, downloaded routes and research
pages do not need Docker, npm, API keys, or Python packages. Live checks need
internet and depend on provider coverage; missing information remains
unverified. The site listens only on your computer. A phone can download
the archive, but the launchers are for a Windows, Mac or Linux computer.

## Offline classroom option

If street tiles are slow, choose **Use offline highway map** below the map.
For a fully offline presentation, stop the normal server, run **Start
Faculty Demo.cmd** on Windows, or add `--offline-demo` to the terminal
command above. Then open [the planner](http://127.0.0.1:8786/map).
Use **Load Guwahati → Shillong**, then **Test a road closure** and select
way **977963755** for the reproducible detour. This is a scenario, not a
real road closure.

## Research and optional GIS mode

- `research/RouteShield_NER_Evaluation.ipynb`: open in Jupyter and choose
  **Restart Kernel and Run All**. Model inputs and completed results are
  embedded. For live graph recomputation, point the notebook to this
  project's `backend` folder as directed in the notebook.
- `research/RouteShield_Datasets_Preprocessing_and_Scores.md`: dataset
  downloads, provenance, preprocessing and evaluation tables.
- `presentation/`: IEEE-style manuscript draft as PDF and Word. Author
  details are placeholders; this is not a final submission.
- `START HERE - Full Project.md`: optional Docker-backed PostGIS operations,
  reports and fleet simulation. This is not needed to use the normal planner.
- `LOCAL RELIABILITY UPDATE.md`: weather fallback, truck coverage, and
  how the local closure desk handles reports and expirations.

The app is for academic planning. It cannot certify current road access,
vehicle clearance, operational landslide warnings or real truck ETA accuracy.
Do not record a simulated closure as a real report.
