[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$TaskName = "WindowsPowerShellMcpBroker"

try {
    & (Join-Path $PSScriptRoot "Stop-Broker.ps1")
}
catch {
    Write-Warning "Could not request a graceful broker stop: $($_.Exception.Message)"
}

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed per-user startup task: $TaskName" -ForegroundColor Green
} else {
    Write-Host "Startup task is not installed."
}
