@echo off
cd /d "%~dp0"
py -3.14 attendance_event_api_test.py %*
set "attendance_test_exit=%errorlevel%"
pause
exit /b %attendance_test_exit%
