@echo off
setlocal
cd /d "%~dp0"
echo Build the standalone Windows desktop app on YOUR Windows PC.
where py >nul 2>&1
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  set "PY=python"
)
%PY% -m pip install -r requirements.txt
if errorlevel 1 goto fail
%PY% -m pip install pyinstaller
if errorlevel 1 goto fail
%PY% -m PyInstaller --noconfirm --clean --onedir --name MultispanSolarMonitor --add-data "web;web" app.py
if errorlevel 1 goto fail
copy /Y config.json "dist\MultispanSolarMonitor\config.json" >nul
echo.
echo Built: dist\MultispanSolarMonitor\MultispanSolarMonitor.exe
echo Keep the EXE and _internal folder together.
echo Edit the config.json beside the EXE for COM port and ADDR settings.
pause
exit /b 0
:fail
echo Windows EXE build failed. See errors above.
pause
exit /b 1
