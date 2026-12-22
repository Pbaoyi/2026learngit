@echo off
cd /d "%~dp0"
echo ================================================================
echo   Shade ^& Safe Walk - Starting Local 3D Spatial Engine (Port 8000)
echo ================================================================
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
".venv\Scripts\python.exe" app.py --open
pause
