@echo off
rem Переводит задачи Планировщика на скрытый запуск (без окна консоли).
rem Запускать ОТ ИМЕНИ АДМИНИСТРАТОРА: правой кнопкой -> «Запуск от имени администратора».
chcp 65001 >nul
setlocal
set ROOT=%~dp0..
set VBS=%ROOT%\tools\run-hidden.vbs
set TASKS="Afisha Kurgan monitor" "Afisha Kurgan VK" "Afisha Kurgan digest" "Afisha Kurgan venue report" "Afisha Kurgan push reminders" "Afisha Kurgan push soon"

net session >nul 2>&1
if errorlevel 1 (
  echo Нужны права администратора — запрашиваю...
  powershell -NoProfile -Command "Start-Process '%~f0' -Verb RunAs"
  exit /b
)

for %%T in (%TASKS%) do schtasks /Delete /TN %%T /F >nul 2>&1

schtasks /Create /TN "Afisha Kurgan monitor" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\monitor.cmd\"" /SC MINUTE /MO 5 /F >nul
schtasks /Create /TN "Afisha Kurgan VK" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\vk-collect.cmd\"" /SC DAILY /ST 09:00 /F >nul
schtasks /Create /TN "Afisha Kurgan digest" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\digest.cmd\"" /SC DAILY /MO 3 /ST 10:00 /F >nul
schtasks /Create /TN "Afisha Kurgan venue report" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\venue-report.cmd\"" /SC WEEKLY /D MON /ST 10:05 /F >nul
schtasks /Create /TN "Afisha Kurgan push reminders" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\push-reminders.cmd\"" /SC DAILY /ST 10:00 /F >nul
schtasks /Create /TN "Afisha Kurgan push soon" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\push-soon.cmd\"" /SC HOURLY /MO 1 /ST 10:00 /DU 0012:00 /F >nul

echo Готово. Задачи пересозданы со скрытым запуском:
schtasks /Query /TN "Afisha Kurgan monitor" /FO LIST | findstr /C:"TaskName" /C:"Next Run"
echo.
echo Проверить все: schtasks /Query /FO TABLE | findstr /C:"Afisha"
pause
