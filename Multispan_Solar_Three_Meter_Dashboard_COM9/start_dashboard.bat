@echo off
setlocal
cd /d "%~dp0"
echo ============================================
echo Multispan Solar Live RS485 Dashboard
 echo Two DC meters + one AC load meter (COM9 default)
 echo COM port and slave IDs are in config.json
 echo ============================================
where py >nul 2>&1
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  set "PY=python"
)
%PY% --version
if errorlevel 1 (
  echo Install Python 3.10 or newer from python.org, then retry.
  pause
  exit /b 1
)
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo Failed to install pyserial. Check your Python and internet connection.
  pause
  exit /b 1
)
echo.
echo Starting dashboard on http://127.0.0.1:8765
%PY% app.py
echo.
echo Dashboard closed.
pause
