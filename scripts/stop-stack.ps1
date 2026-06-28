param(
  [int[]]$Ports = @(8787, 5173)
)

$ErrorActionPreference = 'Stop'

foreach ($port in $Ports) {
  Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue |
    Where-Object { $_.OwningProcess -ne 0 } |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Stop-Process -Id $_ -Force }
}

"stopped ports: $($Ports -join ', ')"

