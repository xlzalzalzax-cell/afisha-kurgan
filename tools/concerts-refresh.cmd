@echo off
rem Daily concert refresh: ticket sources, current events, review queue.
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set NODE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe
"%PY%" -X utf8 "%ROOT%\tools\concerts_refresh.py" --collect >> "%ROOT%\tools\out\concerts-refresh.stdout.log" 2>&1
