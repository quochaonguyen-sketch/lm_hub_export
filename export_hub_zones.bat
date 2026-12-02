@echo off
setlocal
cd /d "%~dp0"
py -3.14 export_hub_zones.py %*
set "HUB_ZONES_EXIT=%errorlevel%"
pause
exit /b %HUB_ZONES_EXIT%
