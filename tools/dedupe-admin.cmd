@echo off
rem Daily duplicate check in the admin panel (published + drafts).
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
"%PY%" -X utf8 "%ROOT%\tools\dedupe_admin.py" --apply >> "%ROOT%\tools\out\dedupe-admin.stdout.log" 2>&1
