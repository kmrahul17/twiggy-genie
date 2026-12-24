@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto pythonmissing
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
if not exist "data\intents.json" (
  ".venv\Scripts\python.exe" -m scripts.seed_data
  if errorlevel 1 goto failed
)
echo Open http://127.0.0.1:8000 in your browser after the server starts.
".venv\Scripts\python.exe" -m scripts.serve
if errorlevel 1 goto failed
exit /b 0
:pythonmissing
echo Python 3.12 with the Windows Python launcher is required. See README.md.
pause
exit /b 1
:failed
echo Setup or startup failed. See the error above and the steps in README.md.
pause
exit /b 1
