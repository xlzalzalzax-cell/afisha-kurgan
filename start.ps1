# Запуск «Афиши · Курган» на локальной машине.
#
#   .\start.ps1                 пересобрать данные и поднять сервер на 8765
#   .\start.ps1 -Port 8080      другой порт
#   .\start.ps1 -SkipData       не пересобирать data.js, просто отдать текущее
#
# Python ищется в таком порядке: $env:AFISHA_PYTHON, python в PATH, встроенный рантайм DSH.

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
  Write-Host "Не нашёл Python 3. Укажите путь: `$env:AFISHA_PYTHON = 'C:\...\python.exe'" -ForegroundColor Red
  exit 1
}

Write-Host "Python: $python" -ForegroundColor DarkGray

if (-not $SkipData) {
  Write-Host "`nПересобираю данные…" -ForegroundColor Cyan
  & $python -X utf8 "$root\tools\build_data.py"
  if ($LASTEXITCODE -ne 0) { Write-Host "Сборка данных завершилась с ошибками — проверьте app/data/events.json" -ForegroundColor Yellow }
}

Write-Host "`nОткрывайте: http://127.0.0.1:$Port/" -ForegroundColor Green
Write-Host "На Android: меню браузера → «Установить приложение»`n" -ForegroundColor DarkGray
& $python -X utf8 "$root\tools\serve.py" --port $Port
