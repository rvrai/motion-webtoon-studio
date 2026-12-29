@echo off
rem Opens the control panel. Nothing runs until you press Start; closing the window stops everything.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo The .venv folder is missing. See "First-time setup" in HOW-TO-USE.md.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0panel.py"
