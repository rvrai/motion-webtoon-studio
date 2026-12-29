@echo off
rem First-time setup. Installs into this folder only; needs Python 3.12 and, for the packages, the internet.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo Python 3.12 was not found. Install it from python.org, then run this again.
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt -r requirements-models.txt
if errorlevel 1 (
  echo The packages could not be installed. Check the internet connection and run this again.
  pause
  exit /b 1
)
echo Checking and installing the models. This takes a few minutes...
".venv\Scripts\python.exe" models_setup.py install model-parts
if errorlevel 1 (
  echo Put every model file from the release into the "model-parts" folder here, then run this again.
  pause
  exit /b 1
)
echo.
echo Ready. Double-click "Start Webtoon Studio.cmd".
pause
