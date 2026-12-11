@echo off
cd /d "%~dp0backend"
echo Development dashboard - open http://127.0.0.1:8766/ in your browser.
echo Press Ctrl+C in this window to stop the planner.
python -m ner.planner_server --port 8766
if errorlevel 1 pause
