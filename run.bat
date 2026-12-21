@echo off
cd /d "%~dp0"
set PY=py
where py >nul 2>nul || set PY=python
%PY% -c "import cv2, numpy, mss" >nul 2>nul || (
  echo Installing the screen overlay packages - one time only...
  %PY% -m pip install --user -r requirements.txt
)
where %PY%w >nul 2>nul && (start "" %PY%w main.py & exit /b)
%PY% main.py
if errorlevel 1 pause
