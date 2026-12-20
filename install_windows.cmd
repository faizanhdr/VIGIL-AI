@echo off
setlocal
cd /d "%~dp0"
py -3.12 -c "import struct; assert struct.calcsize('P') == 8" >nul 2>nul
if errorlevel 1 (
  echo Install 64-bit Python 3.12 with the Python launcher first.
  echo Then run this file again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import sys, struct; assert sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8"
if errorlevel 1 (
  echo The existing .venv is not 64-bit Python 3.12. Use a fresh extracted project folder.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -c "import cv2, mediapipe as mp, serial; assert hasattr(mp, 'solutions') and hasattr(mp.solutions, 'face_mesh'); print('VIGIL AI environment ready.')"
if errorlevel 1 goto failed
echo.
echo Setup completed. Upload the Arduino sketch, close Serial Monitor, then run run_windows.cmd.
pause
exit /b 0
:failed
echo.
echo Setup failed. Read the error above; keep this window for troubleshooting.
pause
exit /b 1
