@echo off
rem Daily push reminder: "tomorrow in the afisha" for events marked "I'm going".
rem Scheduled task: "Afisha Kurgan push reminders".
chcp 65001 >nul
rem Local scheduled task is retired: automation runs on the VPS (cron).
if not "%AFISHA_ALLOW_LOCAL_TASKS%"=="1" exit /b 0
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set LOG=%ROOT%\tools\out\push-reminders.log

for /f "delims=" %%i in ('type "%ROOT%\tools\bin\analytics-token.txt"') do set TOKEN=%%i

echo === %DATE% %TIME% === >> "%LOG%"
set PYTHONIOENCODING=utf-8
"%PY%" -X utf8 "%ROOT%\tools\push_reminders.py" --token "%TOKEN%" >> "%LOG%" 2>&1
