$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$log = Join-Path $root 'tools\out\cinema.log'
$env:SSH_KEY = Join-Path $root 'tools\bin\keys\afisha_vps'
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
"=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -FilePath $log -Append -Encoding utf8

& $py -X utf8 (Join-Path $root 'tools\cinema_update.py') *>> $log
if ($LASTEXITCODE -ne 0) { throw "cinema_update failed: $LASTEXITCODE" }
& $py -X utf8 (Join-Path $root 'tools\build_data.py') *>> $log
if ($LASTEXITCODE -ne 0) { throw "build_data failed: $LASTEXITCODE" }
& $py -X utf8 (Join-Path $root 'tools\deploy\publish.py') --host 85.198.101.95 --domain afisha-kurgan.ru *>> $log
if ($LASTEXITCODE -ne 0) { throw "publish failed: $LASTEXITCODE" }
