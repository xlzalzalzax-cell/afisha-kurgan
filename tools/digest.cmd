@echo off
rem Digest of afisha changes. Task Scheduler calls it every 3 days.
chcp 65001 >nul
setlocal
set "PY=python"
where python >nul 2>&1
if errorlevel 1 set "PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
"%PY%" -X utf8 "%~dp0digest.py" %*
endlocal
