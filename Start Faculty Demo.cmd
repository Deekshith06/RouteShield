@echo off
cd /d "%~dp0backend"
where py >nul 2>nul && (set "PYTHON=py -3") || (set "PYTHON=python")
%PYTHON% -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
if errorlevel 1 (
  echo RouteShield needs Python 3.10 or later. No Python packages are required.
  pause
  exit /b 1
)
echo Open http://127.0.0.1:8786/map in your browser.
echo Keep this window open. Press Ctrl+C to stop.
%PYTHON% -B -m ner.planner_server --port 8786 --offline-demo
if errorlevel 1 pause
