@echo off
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set NODE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe
set DSH_NODE_EXECUTABLE=%NODE%
set PYTHONIOENCODING=utf-8
"%PY%" -X utf8 "%ROOT%\tools\quicktickets_manual.py"
echo.
echo Готово. Если обновление прошло, запустите tools\apply-server-changes.cmd
pause
