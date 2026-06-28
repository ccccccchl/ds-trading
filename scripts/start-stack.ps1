param(
  [switch]$AutoStartLoop,
  [int]$BackendPort = 8787,
  [int]$FrontendPort = 5173
)

$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..')
$LogDir = Join-Path $Root 'logs'
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

function Stop-PortOwner([int]$Port) {
  Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.OwningProcess -ne 0 } |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Stop-Process -Id $_ -Force }
}

Stop-PortOwner $BackendPort
Stop-PortOwner $FrontendPort

$backendArgs = @(
  '-m', 'backend.app.main',
  '--host', '0.0.0.0',
  '--port', "$BackendPort"
)
if ($AutoStartLoop) {
  $backendArgs += '--auto-start-loop'
}

$backend = Start-Process `
  -FilePath python `
  -ArgumentList $backendArgs `
  -WorkingDirectory $Root `
  -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $LogDir 'backend-dev.out.log') `
  -RedirectStandardError (Join-Path $LogDir 'backend-dev.err.log') `
  -PassThru

$frontend = Start-Process `
  -FilePath npm.cmd `
  -ArgumentList @('--prefix', 'frontend', 'run', 'dev', '--', '--port', "$FrontendPort") `
  -WorkingDirectory $Root `
  -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $LogDir 'frontend-dev.out.log') `
  -RedirectStandardError (Join-Path $LogDir 'frontend-dev.err.log') `
  -PassThru

"backend=$($backend.Id) frontend=$($frontend.Id) logs=$LogDir"
