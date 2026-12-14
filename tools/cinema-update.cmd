@echo off
rem Ручной запуск ежедневного обновления кино на сервере.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0cinema-update.ps1"
