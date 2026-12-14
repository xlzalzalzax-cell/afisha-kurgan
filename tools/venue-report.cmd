@echo off
rem Weekly: PDF reports for venues + text summary to Telegram.
rem Scheduled task: "Afisha Kurgan venue report".
chcp 65001 >nul
rem Local scheduled task is retired: automation runs on the VPS (cron).
if not "%AFISHA_ALLOW_LOCAL_TASKS%"=="1" exit /b 0
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set NODE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe
set LOG=%ROOT%\tools\out\venue-report.log

for /f "delims=" %%i in ('type "%ROOT%\tools\bin\analytics-token.txt"') do set TOKEN=%%i

echo === %DATE% %TIME% === >> "%LOG%"
set DSH_NODE_EXECUTABLE=%NODE%
set PYTHONIOENCODING=utf-8
"%PY%" -X utf8 "%ROOT%\tools\venue_report_pdf.py" --token "%TOKEN%" --all >> "%LOG%" 2>&1
"%PY%" -X utf8 "%ROOT%\tools\venue_report.py" --token "%TOKEN%" >> "%LOG%" 2>&1
