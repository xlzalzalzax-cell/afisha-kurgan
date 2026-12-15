@echo off
rem Starts the local admin panel: http://127.0.0.1:8790/admin/
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set AFISHA_DEPLOY_LOCAL=1

echo Админка: http://127.0.0.1:8790/admin/
echo Закрыть это окно — остановить админку.
"%PY%" -X utf8 "%ROOT%\tools\admin_server.py"
pause
