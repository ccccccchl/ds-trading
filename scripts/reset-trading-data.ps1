param(
  [double]$InitialCapital = 1500
)

$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..')
$DataDir = Join-Path $Root 'data'
$LogDir = Join-Path $Root 'logs'
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$Archive = Join-Path $LogDir "reset-$Stamp"
$DataArchive = Join-Path $Archive 'data'
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$StartedAt = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ')

New-Item -ItemType Directory -Path $DataArchive -Force | Out-Null
if (Test-Path $DataDir) {
  Get-ChildItem -Path $DataDir -File -ErrorAction SilentlyContinue | ForEach-Object {
    Move-Item -LiteralPath $_.FullName -Destination (Join-Path $DataArchive $_.Name) -Force
  }
}

New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
foreach ($name in @('decisions.jsonl', 'rounds.jsonl', 'equity.jsonl')) {
  [System.IO.File]::WriteAllText((Join-Path $DataDir $name), '', $Utf8NoBom)
}

$state = [ordered]@{
  started_at = $StartedAt
  initial_capital = $InitialCapital
  peak_equity = $InitialCapital
  consecutive_equity_drop_rounds = 0
  loss_cooldown_until = $null
} | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText((Join-Path $DataDir 'state.json'), $state, $Utf8NoBom)

"archive=$Archive"
