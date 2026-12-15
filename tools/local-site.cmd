@echo off
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe

echo Локальный предпросмотр сайта: http://127.0.0.1:8080/
echo Данные берутся из %ROOT%\app\data.
"%PY%" -m http.server 8080 --bind 127.0.0.1 --directory "%ROOT%\app"
pause
