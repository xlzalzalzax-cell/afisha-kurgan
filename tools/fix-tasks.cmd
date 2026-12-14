@echo off
rem Пересоздаёт все задачи Планировщика Afisha Kurgan со скрытым запуском.
rem Запускать ОТ ИМЕНИ АДМИНИСТРАТОРА: правой кнопкой -> «Запуск от имени администратора».
chcp 65001 >nul
setlocal
set ROOT=%~dp0..
set VBS=%ROOT%\tools\run-hidden.vbs

net session >nul 2>&1
if errorlevel 1 (
  echo Нужны права администратора — запрашиваю...
  powershell -NoProfile -Command "Start-Process '%~f0' -Verb RunAs"
  exit /b
)

rem Удаляем только задачи Afisha Kurgan, чтобы не задеть чужие задачи.
for %%T in (
  "Afisha Kurgan monitor"
  "Afisha Kurgan VK"
  "Afisha Kurgan concerts"
  "Afisha Kurgan aggregators"
  "Afisha Kurgan dedupe"
  "Afisha Kurgan source agent"
  "Afisha Kurgan digest"
  "Afisha Kurgan venue report"
  "Afisha Kurgan push reminders"
  "Afisha Kurgan push soon"
) do schtasks /Delete /TN %%T /F >nul 2>&1

schtasks /Create /TN "Afisha Kurgan monitor" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\monitor.cmd\"" /SC MINUTE /MO 5 /F >nul
schtasks /Create /TN "Afisha Kurgan VK" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\vk-collect.cmd\"" /SC DAILY /ST 09:00 /F >nul
schtasks /Create /TN "Afisha Kurgan concerts" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\concerts-refresh.cmd\"" /SC DAILY /ST 09:30 /F >nul
schtasks /Create /TN "Afisha Kurgan aggregators" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\aggregators-update.cmd\"" /SC DAILY /ST 09:45 /F >nul
schtasks /Create /TN "Afisha Kurgan dedupe" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\dedupe-admin.cmd\"" /SC DAILY /ST 09:50 /F >nul
schtasks /Create /TN "Afisha Kurgan source agent" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\source-check-agent.cmd\"" /SC MINUTE /MO 1 /F >nul
schtasks /Create /TN "Afisha Kurgan digest" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\digest.cmd\"" /SC DAILY /MO 3 /ST 10:00 /F >nul
schtasks /Create /TN "Afisha Kurgan venue report" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\venue-report.cmd\"" /SC WEEKLY /D MON /ST 10:05 /F >nul
schtasks /Create /TN "Afisha Kurgan push reminders" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\push-reminders.cmd\"" /SC DAILY /ST 10:00 /F >nul
schtasks /Create /TN "Afisha Kurgan push soon" /TR "wscript.exe //nologo \"%VBS%\" \"%ROOT%\tools\push-soon.cmd\"" /SC HOURLY /MO 1 /ST 10:00 /DU 0012:00 /F >nul

echo Готово. Задачи пересозданы со скрытым запуском:
schtasks /Query /FO TABLE | findstr /C:"Afisha Kurgan"
pause
