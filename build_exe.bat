@echo off
cd /d "%~dp0"
set PY=py
where py >nul 2>nul || set PY=python
echo Installing build tools (one time)...
%PY% -m pip install --user -q -r requirements.txt pyinstaller
%PY% build.py
if errorlevel 1 (echo. & echo Build failed - see the messages above. & pause & exit /b 1)
echo.
echo PoE2Stasher.exe is in the dist\PoE2Stasher folder.
start "" "dist\PoE2Stasher"
pause
