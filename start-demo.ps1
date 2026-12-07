# Демо-запуск «Афиши · Курган» для проверки на живых людях.
#
#   .\start-demo.ps1                 пересобрать данные и открыть доступ по локальной сети
#   .\start-demo.ps1 -Port 8080
#   .\start-demo.ps1 -SkipData
#
# Скрипт печатает адрес для телефона. Телефон и компьютер должны быть в одной Wi-Fi сети.
#
# ВАЖНО: по http://<LAN-IP> приложение откроется и покажет афишу, но service worker
# (офлайн-режим и установка на домашний экран) работает только на https или localhost.
# Варианты для нормальной установки на телефон:
#   1) adb reverse tcp:8765 tcp:8765  → на телефоне открыть http://localhost:8765
#   2) туннель: cloudflared tunnel --url http://127.0.0.1:8765 (даст https-адрес)
#   3) самоподписанный сертификат на этом сервере

param(
  [int]$Port = 8765,
  [switch]$SkipData
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

$python = $null
foreach ($candidate in @(
    $env:AFISHA_PYTHON,
    'python',
    "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
)) {
  if (-not $candidate) { continue }
  try {
    $check = & $candidate -c "import sys; print(sys.version_info.major)" 2>$null
    if ($LASTEXITCODE -eq 0 -and "$check".Trim() -eq '3') { $python = $candidate; break }
  } catch { }
}

if (-not $python) {
  Write-Host "Не нашёл Python 3. Укажите: `$env:AFISHA_PYTHON = 'C:\...\python.exe'" -ForegroundColor Red
  exit 1
}

if (-not $SkipData) {
  Write-Host "Пересобираю афишу…" -ForegroundColor Cyan
  & $python -X utf8 "$root\tools\build_data.py"
}

$lan = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
  Where-Object {
    $_.IPAddress -notlike '127.*' -and
    $_.IPAddress -notlike '169.254.*' -and
    $_.PrefixOrigin -ne 'WellKnown'
  } | Select-Object -First 1

Write-Host "`nДемо для проверки:" -ForegroundColor Green
Write-Host "  на этом компьютере: http://127.0.0.1:$Port/"
if ($lan) {
  Write-Host "  с телефона в той же сети: http://$($lan.IPAddress):$Port/" -ForegroundColor Yellow
  Write-Host "  (офлайн-режим и установка на телефон требуют https или localhost — см. шапку скрипта)"
} else {
  Write-Host "  LAN-адрес не определился — проверьте подключение к сети"
}
Write-Host "`nCtrl+C — остановить.`n" -ForegroundColor DarkGray

& $python -X utf8 "$root\tools\serve.py" --port $Port --bind 0.0.0.0
