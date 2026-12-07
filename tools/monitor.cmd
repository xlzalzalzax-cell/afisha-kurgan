@echo off
rem Monitoring check every 5 minutes (site availability, data, API, certificate).
rem Scheduled task: "Afisha Kurgan monitor".
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set LOG=%ROOT%\tools\out\monitor.log

echo === %DATE% %TIME% === >> "%LOG%"
set PYTHONIOENCODING=utf-8
set AFISHA_URL=https://afisha-kurgan.ru
"%PY%" -X utf8 "%ROOT%\tools\monitor.py" >> "%LOG%" 2>&1
