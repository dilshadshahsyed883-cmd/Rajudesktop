[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$BrokerHome = Join-Path $env:LOCALAPPDATA "WindowsPowerShellMcp"
$StartScript = Join-Path $PSScriptRoot "start-broker.ps1"
$PidPath = Join-Path $BrokerHome "broker.pid"
$LogPath = Join-Path $BrokerHome "broker.log"

New-Item -ItemType Directory -Path $BrokerHome -Force | Out-Null
Set-Content -LiteralPath $PidPath -Value $PID -NoNewline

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
    Remove-Item -LiteralPath $PidPath -Force -ErrorAction SilentlyContinue
}
