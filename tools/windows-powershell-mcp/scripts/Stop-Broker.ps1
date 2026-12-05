[CmdletBinding()]
param()

$ErrorActionPreference = "Continue"
$TaskName = "WindowsPowerShellMcpBroker"
$BrokerHome = Join-Path $env:LOCALAPPDATA "WindowsPowerShellMcp"
$PidPath = Join-Path $BrokerHome "broker.pid"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}

if (Test-Path -LiteralPath $PidPath) {
    $rawPid = (Get-Content -LiteralPath $PidPath -Raw).Trim()
    $brokerPid = 0
    if ([int]::TryParse($rawPid, [ref]$brokerPid) -and $brokerPid -gt 0) {
        & taskkill.exe /PID $brokerPid /T /F | Out-Null
    }
    Remove-Item -LiteralPath $PidPath -Force -ErrorAction SilentlyContinue
}

Write-Host "Broker stop requested. If it was started in a foreground terminal, press Ctrl+C there."
