[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$BrokerHome = Join-Path $env:LOCALAPPDATA "WindowsPowerShellMcp"
$StartScript = Join-Path $PSScriptRoot "start-broker.ps1"
$LogPath = Join-Path $BrokerHome "broker.log"

New-Item -ItemType Directory -Path $BrokerHome -Force | Out-Null
try {
    "[$(Get-Date -Format o)] Starting per-user Windows MCP broker." | Add-Content -LiteralPath $LogPath
    & $StartScript *>> $LogPath
    $exitCode = $LASTEXITCODE
    if ($null -eq $exitCode) { $exitCode = 0 }
    "[$(Get-Date -Format o)] Broker process exited with code $exitCode." | Add-Content -LiteralPath $LogPath
    exit $exitCode
}
catch {
    "[$(Get-Date -Format o)] Broker startup failed: $($_ | Out-String)" | Add-Content -LiteralPath $LogPath
    exit 1
}
finally {
}
