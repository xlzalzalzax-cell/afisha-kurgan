# Перенос тяжёлых приложений с C: на D: без переустановки.
#
# ЗАПУСКАТЬ ОТ ИМЕНИ АДМИНИСТРАТОРА:
#   правый клик по PowerShell → «Запуск от имени администратора», затем
#   cd D:\Projects\afisha-kurgan\tools\disk
#   .\move-apps-to-d.ps1 -DryRun          # только показать план
#   .\move-apps-to-d.ps1                  # выполнить
#   .\move-apps-to-d.ps1 -Only Steam      # только Steam
#
# Как работает: папка копируется на D:\Apps\<Имя>, затем на её месте создаётся
# junction (символическая связь каталога). Пути в реестре, службах и ярлыках
# остаются прежними, поэтому приложения продолжают работать как обычно.
#
# ВАЖНО: перед запуском закройте Steam, Creative Cloud, Resolume и FL Studio.
# Для Adobe перенос — компромисс: Creative Cloud может ругаться на обновления.
# Надёжнее для Adobe переустановка с выбором диска.

param(
  [switch]$DryRun,
  [switch]$AutoClose,
  [string[]]$Only = @(),
  [string]$TargetRoot = 'D:\Apps'
)

$ErrorActionPreference = 'Stop'

$apps = @(
  @{ Name = 'Steam';       Path = 'C:\Program Files (x86)\Steam';      Process = @('steam', 'steamwebhelper', 'steamservice') },
  @{ Name = 'Resolume';    Path = 'C:\Program Files\Resolume Arena';   Process = @('Resolume Arena', 'Arena') },
  @{ Name = 'ImageLine';   Path = 'C:\Program Files\Image-Line';       Process = @('FL Studio', 'FL64', 'FL') },
  @{ Name = 'Adobe';       Path = 'C:\Program Files\Adobe';            Process = @('Adobe Desktop Service', 'Creative Cloud', 'CCLibrary', 'CCXProcess') }
)

function Write-Step($text) { Write-Host "  $text" }
function Fail($text) { Write-Host "  ✗ $text" -ForegroundColor Red; exit 1 }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

Write-Host "`nПеренос приложений на $TargetRoot" -ForegroundColor Cyan
Write-Host "Режим: $(if ($DryRun) { 'проверка (ничего не меняем)' } else { 'боевой' })"
Write-Host "Права администратора: $(if ($isAdmin) { 'есть' } else { 'НЕТ' })`n"

if (-not $isAdmin -and -not $DryRun) {
  Write-Host "Запрашиваю права администратора (появится окно UAC)…" -ForegroundColor Yellow
  $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
  if ($Only.Count -gt 0) { $arguments += @('-Only', ($Only -join ',')) }
  if ($AutoClose) { $arguments += '-AutoClose' }
  if ($TargetRoot -ne 'D:\Apps') { $arguments += @('-TargetRoot', $TargetRoot) }
  try {
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $arguments | Out-Null
  } catch {
    Fail "Повышение прав отменено. Запустите PowerShell «от имени администратора» и повторите."
  }
  exit
}

$selected = $apps | Where-Object { $Only.Count -eq 0 -or $Only -contains $_.Name }
if (-not $selected) { Fail "Не найдено ни одного из приложений: $($Only -join ', ')" }

$totalFreed = 0

foreach ($app in $selected) {
  $source = $app.Path
  $target = Join-Path $TargetRoot $app.Name

  Write-Host "$($app.Name)" -ForegroundColor Yellow
  if (-not (Test-Path $source)) { Write-Step "нет каталога $source — пропускаю"; continue }

  $item = Get-Item $source -Force
  if ($item.LinkType) { Write-Step "уже связь на $($item.Target) — пропускаю"; continue }

  $size = (Get-ChildItem $source -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
  Write-Step ("объём: {0:N2} ГБ" -f ($size / 1GB))

  # запущенные процессы мешают копированию
  $running = @()
  foreach ($p in $app.Process) {
    $running += Get-Process -Name $p -ErrorAction SilentlyContinue
  }
  if ($running) {
    $names = ($running | Select-Object -ExpandProperty ProcessName -Unique) -join ', '
    if ($AutoClose) {
      Write-Step "закрываю: $names"
      $running | Stop-Process -Force -ErrorAction SilentlyContinue
      Start-Sleep -Seconds 3
    } else {
      Write-Step "ЗАПУЩЕНО: $names — закройте приложение и повторите (или добавьте -AutoClose)"
      continue
    }
  }

  if ($DryRun) {
      Write-Step ("план: {0} → {1}, затем junction, освободит ~{2:N2} ГБ" -f $source, $target, ($size / 1GB))
    $totalFreed += $size
    continue
  }

  if (Test-Path $target) { Fail "цель уже существует: $target — удалите её или укажите другой -TargetRoot" }

  New-Item -ItemType Directory -Path $TargetRoot -Force | Out-Null
  Write-Step "копирую на D: (несколько минут)…"
  robocopy $source $target /E /MOVE /R:1 /W:1 /NFL /NDL /NJH /NJS | Out-Null
  $code = $LASTEXITCODE
  if ($code -ge 8) { Fail "robocopy вернул $code — копирование не удалось, исходник не тронут" }

  if (Test-Path $source) {
    $left = (Get-ChildItem $source -Recurse -File -Force -ErrorAction SilentlyContinue).Count
    if ($left -gt 0) { Fail "в источнике осталось $left файлов (заняты?) — связь не создаю, проверьте $source" }
    Remove-Item $source -Force -Recurse -ErrorAction SilentlyContinue
  }

  cmd /c mklink /J "$source" "$target" | Out-Null
  if (-not (Test-Path $source)) { Fail "не удалось создать связь $source → $target (папка уже на D:)" }

  $totalFreed += $size
  Write-Step "готово: $source → $target"
}

Write-Host ""
if ($DryRun) {
  Write-Host ("Можно освободить примерно {0:N2} ГБ на C:" -f ($totalFreed / 1GB)) -ForegroundColor Cyan
  Write-Host "Запустите без -DryRun в окне администратора, чтобы выполнить." -ForegroundColor DarkGray
} else {
  Write-Host ("Освобождено на C: примерно {0:N2} ГБ" -f ($totalFreed / 1GB)) -ForegroundColor Green
  $drive = [System.IO.DriveInfo]::new('C')
  Write-Host ("Свободно на C: {0:N0} МБ" -f ($drive.AvailableFreeSpace / 1MB))
}
