@echo off
cd /d "%~dp0"
py -3.14 export_dtc_history.py %*
pause
