@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run install_windows.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" vigil_ai.py
if errorlevel 1 (
  echo.
  echo VIGIL AI exited with an error. Read the details above.
  pause
  exit /b 1
)
