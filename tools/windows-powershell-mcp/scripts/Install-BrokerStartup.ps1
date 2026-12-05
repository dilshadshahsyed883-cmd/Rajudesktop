[CmdletBinding()]
param(
    [switch]$StartNow
)

$ErrorActionPreference = "Stop"
$TaskName = "WindowsPowerShellMcpBroker"
$BackgroundScript = Join-Path $PSScriptRoot "Start-BrokerBackground.ps1"
$PowerShell = (Get-Command pwsh -ErrorAction Stop).Source
$CurrentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

if ($PSVersionTable.PSVersion.Major -lt 7) {
    throw "PowerShell 7 or newer is required."
}
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js 24 or newer is required."
}
$nodeVersion = [version]((node --version).TrimStart("v"))
if ($nodeVersion.Major -lt 24) {
    throw "Node.js 24 or newer is required. Detected $nodeVersion."
}
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw ".NET 8 SDK is required."
}

$arguments = '-NoLogo -NoProfile -WindowStyle Hidden -File "' + $BackgroundScript + '"'
$action = New-ScheduledTaskAction -Execute $PowerShell -Argument $arguments
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
$principal = New-ScheduledTaskPrincipal -UserId $CurrentUser -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Starts the per-user Windows PowerShell MCP broker at interactive logon." -Force | Out-Null

Write-Host "Installed per-user startup task: $TaskName" -ForegroundColor Green
Write-Host "Runs only when $CurrentUser is logged on; it does not elevate."
if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Broker startup task launched. Check %LOCALAPPDATA%\WindowsPowerShellMcp\broker.log."
} else {
    Write-Host "Sign out and back in to start the broker, or run Start-ScheduledTask -TaskName '$TaskName'."
}
