@echo off
rem Manual QuickTickets checks only: the admin button queues them for the computer,
rem while the server updates Gulliver from the reserve ProSchools source.
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set NODE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe
set DSH_NODE_EXECUTABLE=%NODE%
set PYTHONIOENCODING=utf-8
set LOG=%ROOT%\tools\out\quicktickets-agent.log

echo === %DATE% %TIME% === >> "%LOG%"
"%PY%" -X utf8 "%ROOT%\tools\source_check_agent.py" --once --target local --url https://afisha-kurgan.ru >> "%LOG%" 2>&1
