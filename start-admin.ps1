# Запуск веб-админки афиши.
#
#   .\start-admin.ps1                http://127.0.0.1:8790/admin/
#   .\start-admin.ps1 -Port 8080
#   .\start-admin.ps1 -Lan           открыть доступ по локальной сети (демо-режим)

param(
  [int]$Port = 8790,
  [switch]$Lan
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# статистика в админке: подтягиваем токен с сервера, если он сохранён
$tokenFile = Join-Path $root 'tools\bin\analytics-token.txt'
if (-not $env:AFISHA_ANALYTICS_URL) { $env:AFISHA_ANALYTICS_URL = 'https://85.198.101.95.nip.io' }
if (-not $env:AFISHA_ANALYTICS_TOKEN -and (Test-Path $tokenFile)) {
  $env:AFISHA_ANALYTICS_TOKEN = (Get-Content $tokenFile -Raw).Trim()
}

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

$bind = if ($Lan) { '0.0.0.0' } else { '127.0.0.1' }

if ($Lan) {
  $lan = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1
  if ($lan) {
    Write-Host "Админка по сети: http://$($lan.IPAddress):$Port/admin/  (токен в tools\out\admin.token)" -ForegroundColor Yellow
  }
  Write-Host "ВНИМАНИЕ: демо-режим, доступ защищён только токеном." -ForegroundColor DarkYellow
}

& $python -X utf8 "$root\tools\admin_server.py" --port $Port --bind $bind
