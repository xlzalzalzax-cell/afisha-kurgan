# Один раз запускает Chrome с отладкой — скрипты (shots.mjs, e2e.mjs) подключаются к нему.
#
#   .\tools\browser.ps1            # запустить в фоне
#   .\tools\browser.ps1 -Stop      # остановить
#
# Зачем: браузер внутри песочницы Harness не стартует (блокируется на уровне
# процессов), поэтому Chrome живёт отдельно, а скрипты общаются с ним по порту.
# Это одно подтверждение на сессию вместо одного на каждый снимок экрана.

param(
  [int]$Port = 9333,
  [switch]$Stop
)

$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
$profile = Join-Path $env:TEMP "afisha-chrome-shared"

if ($Stop) {
  $procs = Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*remote-debugging-port=$Port*" }
  if ($procs) { $procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "Chrome остановлен" }
  else { "Chrome с портом $Port не найден" }
  return
}

try {
  $v = Invoke-WebRequest "http://127.0.0.1:$Port/json/version" -UseBasicParsing -TimeoutSec 2
  "Chrome уже работает: $(( $v.Content | ConvertFrom-Json).Browser)"
  return
} catch { }

New-Item -ItemType Directory -Force -Path $profile | Out-Null
Start-Process -FilePath $chrome -ArgumentList @(
  '--headless=new', '--disable-gpu', '--hide-scrollbars', '--mute-audio',
  '--no-first-run', '--no-default-browser-check', '--disable-extensions',
  '--disable-background-networking', '--disable-features=Translate,MediaRouter',
  "--remote-debugging-port=$Port", "--user-data-dir=$profile", 'about:blank'
) -WindowStyle Hidden | Out-Null

for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Milliseconds 250
  try {
    $v = Invoke-WebRequest "http://127.0.0.1:$Port/json/version" -UseBasicParsing -TimeoutSec 1
    "Chrome запущен: $(( $v.Content | ConvertFrom-Json).Browser) на порту $Port"
    return
  } catch { }
}
"Chrome не поднялся — проверьте, разрешён ли запуск вне песочницы"
