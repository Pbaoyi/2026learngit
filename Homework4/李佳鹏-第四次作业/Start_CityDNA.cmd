@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Creating the local Python environment...
    py -3.11 -m venv .venv || python -m venv .venv || goto failed
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import fastapi, pydantic, pyproj, requests, uvicorn" >nul 2>&1
if errorlevel 1 (
    echo Installing CityDNA dependencies from requirements.txt...
    "%PY%" -m pip install -r requirements.txt || goto failed
)
"%PY%" -X utf8 -B run.py %*
if errorlevel 1 goto failed
exit /b 0
:failed
echo Check Python 3.11 and requirements.txt. See README.md for help.
pause
exit /b 1
