@echo off
rem Ежедневное обновление фильмов и публикация афиши.
rem Задача: "Afisha Kurgan Cinema" (09:00).
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set SSH_KEY=%ROOT%\tools\bin\keys\afisha_vps
set LOG=%ROOT%\tools\out\cinema.log

if not exist "%ROOT%\tools\out" mkdir "%ROOT%\tools\out"
echo === %DATE% %TIME% === >> "%LOG%"

"%PY%" -X utf8 "%ROOT%\tools\cinema_update.py" >> "%LOG%" 2>&1
if errorlevel 1 (
  echo обновление фильмов не удалось >> "%LOG%"
  exit /b 1
)

"%PY%" -X utf8 "%ROOT%\tools\build_data.py" >> "%LOG%" 2>&1
if errorlevel 1 exit /b 1

"%PY%" -X utf8 "%ROOT%\tools\deploy\publish.py" --host 85.198.101.95 --domain afisha-kurgan.ru >> "%LOG%" 2>&1
exit /b %ERRORLEVEL%
