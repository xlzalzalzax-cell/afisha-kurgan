@echo off
rem Локальные задачи Afisha Kurgan теперь отключены: автоматизация работает на сервере (cron).
rem Этот файл можно запустить от имени администратора, чтобы гарантированно выключить локальные задачи.
chcp 65001 >nul
setlocal
net session >nul 2>&1
if errorlevel 1 (
  echo Нужны права администратора — запрашиваю...
  powershell -NoProfile -Command "Start-Process '%~f0' -Verb RunAs"
  exit /b
)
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
) do schtasks /Change /TN %%T /DISABLE >nul 2>&1
echo Локальные задачи Afisha Kurgan отключены.
echo Автоматизация теперь работает на сервере: /opt/afisha-automation на VPS.
pause
