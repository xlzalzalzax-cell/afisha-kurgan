@echo off
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set PYTHONIOENCODING=utf-8
"%PY%" -X utf8 "%ROOT%\tools\apply_server_changes.py"
echo.
pause
