# Публикация «Афиши · Курган» на VPS с вашего компьютера.
#
#   .\tools\deploy\publish.ps1 -Domain afisha.example.ru -Host 203.0.113.10
#   .\tools\deploy\publish.ps1 -Domain ... -Host ... -User deploy -Key C:\Users\me\.ssh\afisha
#   .\tools\deploy\publish.ps1 -Domain ... -Server ... -DryRun      # только показать шаги
#
# Что делает:
#   1. пересобирает данные приложения (build_data.py)
#   2. обновляет health.txt со временем сборки
#   3. пакует app/ в tar.gz и отправляет на сервер
#   4. на сервере распаковывает в /var/www/afisha.new и подменяет каталог через rsync --delete
#
# Требуется: Windows 10/11 (встроенные ssh.exe и tar.exe), настроенный доступ по SSH.
# Первичная настройка сервера — tools/deploy/bootstrap.sh (см. docs/deploy-vps.md).

param(
  [Parameter(Mandatory = $true)][string]$Domain,
  [Parameter(Mandatory = $true)][string]$Server,
  [string]$User = 'root',
  [string]$Key = '',
  [string]$RemotePath = '/var/www/afisha',
  [switch]$SkipBuild,
  [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path))
$appDir = Join-Path $root 'app'

function Find-Python {
  foreach ($candidate in @($env:AFISHA_PYTHON, 'python', "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe")) {
    if (-not $candidate) { continue }
    try {
      $v = & $candidate -c "import sys; print(sys.version_info.major)" 2>$null
      if ($LASTEXITCODE -eq 0 -and "$v".Trim() -eq '3') { return $candidate }
    } catch { }
  }
  return $null
}

$sshArgs = @('-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=15')
if ($Key) { $sshArgs += @('-i', $Key) }
$target = "$User@$Server"

function Invoke-Step($description, [scriptblock]$action) {
  Write-Host "==> $description" -ForegroundColor Cyan
  if ($DryRun) { Write-Host "    (пропущено: DryRun)" -ForegroundColor DarkGray; return }
  & $action
  if ($LASTEXITCODE -ne 0 -and $null -ne $LASTEXITCODE) { throw "Шаг не удался: $description" }
}

if (-not $SkipBuild) {
  $python = Find-Python
  if (-not $python) { throw 'Не найден Python 3 — укажите $env:AFISHA_PYTHON' }
  Invoke-Step 'Пересобираю данные афиши' { & $python -X utf8 (Join-Path $root 'tools\build_data.py') }
}

# health.txt: по нему удобно проверять, что доехала свежая версия
$eventsFile = Join-Path $appDir 'data\events.json'
$count = 0
if (Test-Path $eventsFile) {
  $count = (Get-Content $eventsFile -Raw | ConvertFrom-Json).count
}
$stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm')
Invoke-Step 'Обновляю health.txt' {
  "ok`nupdated: $stamp`nevents: $count" | Set-Content (Join-Path $appDir 'health.txt') -Encoding UTF8
}

$archive = Join-Path $env:TEMP "afisha-$([guid]::NewGuid().ToString('N').Substring(0,8)).tgz"
Invoke-Step 'Упаковываю app/' {
  Push-Location $appDir
  try { & tar.exe -czf $archive . } finally { Pop-Location }
}

Invoke-Step 'Отправляю архив на сервер' {
  & scp.exe @sshArgs $archive "${target}:/tmp/afisha.tgz"
}

Invoke-Step 'Распаковываю и подменяю каталог' {
  $remote = "set -e; rm -rf ${RemotePath}.new; mkdir -p ${RemotePath}.new; " +
            "tar -xzf /tmp/afisha.tgz -C ${RemotePath}.new; " +
            "mkdir -p ${RemotePath}; rsync -a --delete ${RemotePath}.new/ ${RemotePath}/; " +
            "rm -rf ${RemotePath}.new /tmp/afisha.tgz"
  & ssh.exe @sshArgs $target $remote
}

Invoke-Step 'Проверяю сайт' {
  Start-Sleep -Seconds 2
  try {
    $r = Invoke-WebRequest "https://$Domain/health.txt" -UseBasicParsing -TimeoutSec 20
    Write-Host "    health.txt: $($r.Content -replace "`n", ' | ')" -ForegroundColor Green
  } catch {
    Write-Host "    не удалось проверить https://$Domain/health.txt — откройте вручную" -ForegroundColor Yellow
  }
}

if (-not $DryRun -and (Test-Path $archive)) { Remove-Item $archive -Force }

Write-Host ""
Write-Host "Готово: https://$Domain/" -ForegroundColor Green
Write-Host "Событий в сборке: $count · собрано $stamp" -ForegroundColor DarkGray
if ($DryRun) { Write-Host 'Это был DryRun: ничего не отправлено.' -ForegroundColor Yellow }
