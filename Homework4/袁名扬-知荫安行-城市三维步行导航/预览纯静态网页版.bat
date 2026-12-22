@echo off
cd /d "%~dp0"
echo Starting Pure-Static Web Preview on http://127.0.0.1:8080 ...
start "" "http://127.0.0.1:8080"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m http.server 8080 --bind 127.0.0.1 --directory web_dist
) else (
  python -m http.server 8080 --bind 127.0.0.1 --directory web_dist
)
