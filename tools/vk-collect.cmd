@echo off
rem VK communities: collect posts and turn announcements into drafts.
rem Scheduled task: "Afisha Kurgan VK".
chcp 65001 >nul
set ROOT=%~dp0..
set PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
set NODE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe
set LOG=%ROOT%\tools\out\vk.log

echo === %DATE% %TIME% === >> "%LOG%"
set PYTHONIOENCODING=utf-8
"%NODE%" "%ROOT%\tools\vk_parse.mjs" >> "%LOG%" 2>&1
"%PY%" -X utf8 "%ROOT%\tools\vk_ocr.py" --only-undated --max-images 2 >> "%LOG%" 2>&1
"%PY%" -X utf8 "%ROOT%\tools\vk_to_drafts.py" --merge --explain >> "%LOG%" 2>&1
"%PY%" -X utf8 "%ROOT%\tools\vk_import_server.py" --url https://afisha-kurgan.ru >> "%LOG%" 2>&1


