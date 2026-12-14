$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$env:SSH_KEY = Join-Path $root 'tools\bin\keys\afisha_vps'
& $py -X utf8 (Join-Path $root 'tools\deploy\remote.py') --host 85.198.101.95 --user root --cmd "systemctl start afisha-cinema.service && systemctl is-active afisha-cinema.service"
