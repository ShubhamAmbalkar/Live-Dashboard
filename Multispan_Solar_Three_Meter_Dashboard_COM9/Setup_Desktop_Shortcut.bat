@echo off
setlocal
cd /d "%~dp0"
echo Setting up SimuSoft Solar Dashboard...
where py >nul 2>&1
if errorlevel 1 (
  echo Python 3 is not installed or the Python Launcher is missing.
  echo Install Python 3.10+ from https://www.python.org/downloads/windows/
  pause
  exit /b 1
)
py -3 -m pip install -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $desk=[Environment]::GetFolderPath('Desktop'); $s=$ws.CreateShortcut((Join-Path $desk 'SimuSoft Solar Dashboard.lnk')); $s.TargetPath=Join-Path '%~dp0' 'launch_dashboard.vbs'; $s.WorkingDirectory='%~dp0'; $s.Description='Start SimuSoft Solar Energy Monitoring Dashboard'; $s.Save()"
if errorlevel 1 (
  echo Shortcut creation failed. Right-click launch_dashboard.vbs and choose Send to Desktop (create shortcut).
  pause
  exit /b 1
)
echo Desktop shortcut created: SimuSoft Solar Dashboard
pause
