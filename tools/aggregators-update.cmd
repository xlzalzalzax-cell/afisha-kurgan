@echo off
rem Daily automatic collection from HTML event pages (source group rules).
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
"%PY%" -X utf8 "%ROOT%\tools\aggregators_update.py" >> "%ROOT%\tools\out\aggregators.stdout.log" 2>&1
