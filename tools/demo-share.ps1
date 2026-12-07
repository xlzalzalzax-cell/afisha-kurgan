﻿# Демо для обкатки на живых людях.
#
#   .\tools\demo-share.ps1              # доступ по локальной сети (телефон в той же Wi-Fi)
#   .\tools\demo-share.ps1 -Tunnel      # плюс публичный https-адрес через cloudflared
#
# Почему так: установка на телефон и офлайн-режим (service worker) работают только
# по https или на localhost. По локальной сети адрес http://192.168.x.x:8765 —
# приложение откроется полностью, но «Установить» не предложит.

param(
  [int]$Port = 8765,
  [switch]$Tunnel,
  [string]$Cloudflared = 'D:\Projects\afisha-kurgan\tools\bin\cloudflared.exe'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

$python = $null
foreach ($candidate in @($env:AFISHA_PYTHON, 'python', "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe")) {
  if (-not $candidate) { continue }
  try {
    $check = & $candidate -c "import sys; print(sys.version_info.major)" 2>$null
    if ($LASTEXITCODE -eq 0 -and "$check".Trim() -eq '3') { $python = $candidate; break }
  } catch { }
}
if (-not $python) { Write-Host 'Не найден Python 3' -ForegroundColor Red; exit 1 }

$lan = (ipconfig | Select-String 'IPv4' | ForEach-Object {
  if ($_.Line -match '(\d{1,3}(?:\.\d{1,3}){3})') { $matches[1] }
} | Where-Object { $_ -notlike '127.*' -and $_ -notlike '169.254.*' } | Select-Object -First 1)

Write-Host "`nАфиша · Курган — демо" -ForegroundColor Cyan
Write-Host "  на этом компьютере: http://127.0.0.1:$Port/"
if ($lan) { Write-Host "  с телефона (та же Wi-Fi): http://${lan}:$Port/" -ForegroundColor Yellow }
Write-Host "  установка на телефон и офлайн — только по https" -ForegroundColor DarkGray

if ($Tunnel) {
  if (-not (Test-Path $Cloudflared)) {
    Write-Host "`nНет $Cloudflared — скачайте cloudflared.exe или запустите без -Tunnel" -ForegroundColor Red
  } else {
    Write-Host "`nПоднимаю публичный туннель…" -ForegroundColor DarkGray
    $job = Start-Job -ScriptBlock {
      param($exe, $port)
      & $exe tunnel --url "http://127.0.0.1:$port" --protocol http2 --no-autoupdate 2>&1
    } -ArgumentList $Cloudflared, $Port
    $url = $null
    for ($i = 0; $i -lt 40; $i++) {
      Start-Sleep -Milliseconds 700
      $lines = Receive-Job $job -Keep 2>$null
      $url = ($lines | Select-String 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1)
      if ($url) { break }
    }
    if ($url) {
      $public = [regex]::Match($url.ToString(), 'https://[a-z0-9-]+\.trycloudflare\.com').Value
      Write-Host "  публичный адрес: $public" -ForegroundColor Green
      Write-Host "  (адрес живёт, пока открыто это окно; сеть у Cloudflare бывает нестабильной)" -ForegroundColor DarkGray
    } else {
      Write-Host "  туннель не поднялся — сеть не пропускает, используйте локальный адрес" -ForegroundColor Yellow
    }
  }
}

Write-Host "`nCtrl+C — остановить.`n" -ForegroundColor DarkGray
& $python -X utf8 "$root\tools\serve.py" --port $Port --bind 0.0.0.0
