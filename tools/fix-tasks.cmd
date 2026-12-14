@echo off
rem Disable local Afisha Kurgan tasks. Automation runs on the VPS.
rem Run this file as administrator (right click -> Run as administrator).
net session >nul 2>&1
if errorlevel 1 (
  echo This file must be run as administrator.
  pause
  exit /b 1
)
schtasks /Change /TN "Afisha Kurgan monitor" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan VK" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan concerts" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan aggregators" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan dedupe" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan source agent" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan digest" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan venue report" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan push reminders" /DISABLE >nul 2>&1
schtasks /Change /TN "Afisha Kurgan push soon" /DISABLE >nul 2>&1
schtasks /Delete /TN "Afisha Kurgan quicktickets" /F >nul 2>&1
echo Done. Local tasks are disabled. QuickTickets runs only manually now.
pause
