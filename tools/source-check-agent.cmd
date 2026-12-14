@echo off
rem Poll the admin source-check queue once per minute.
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set NODE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe
set CHROME_CDP_PORT=9334
"%PY%" -X utf8 "%ROOT%\tools\source_check_agent.py" --once >> "%ROOT%\tools\out\source-check-agent.stdout.log" 2>&1
