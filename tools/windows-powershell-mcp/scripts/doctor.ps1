$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

Write-Host "Windows PowerShell MCP environment diagnostics" -ForegroundColor Cyan
Write-Host ""

$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) {
    $nodeVersion = [version]((node --version).TrimStart("v"))
    if ($nodeVersion.Major -ge 24) {
        Write-Host "Node: $nodeVersion" -ForegroundColor Green
    } else {
        Write-Host "Node: $nodeVersion (requires 24+)" -ForegroundColor Red
    }
} else {
    Write-Host "Node: missing (requires 24+)" -ForegroundColor Red
}

$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
if ($dotnet) {
    Write-Host " .NET SDK:" -NoNewline
    dotnet --list-sdks
} else {
    Write-Host ".NET SDK: missing (requires 8)" -ForegroundColor Red
}

$pwsh = Get-Command pwsh -ErrorAction SilentlyContinue
if ($pwsh) {
    Write-Host "PowerShell: $($pwsh.Source)" -ForegroundColor Green
    $PSVersionTable.PSVersion.ToString()
} else {
    Write-Host "PowerShell 7 executable: not found (worker uses embedded PowerShell SDK)" -ForegroundColor Yellow
}

$workerProject = Join-Path $ProjectRoot "workers/powershell-worker/PowerShellWorker.csproj"
$brokerPackage = Join-Path $ProjectRoot "apps/broker/package.json"
Write-Host "Worker project: $(Test-Path $workerProject)"
Write-Host "Broker package: $(Test-Path $brokerPackage)"
Write-Host "Workspace dependencies installed: $(Test-Path (Join-Path $ProjectRoot 'node_modules'))"
Write-Host "MCP STDIO adapter built: $(Test-Path (Join-Path $ProjectRoot 'apps/mcp-stdio/dist/server.js'))"
Write-Host "MCP HTTP adapter built: $(Test-Path (Join-Path $ProjectRoot 'apps/mcp-http/dist/server.js'))"
$task = Get-ScheduledTask -TaskName "WindowsPowerShellMcpBroker" -ErrorAction SilentlyContinue
Write-Host "Per-user startup task installed: $([bool]$task)"
$brokerHome = Join-Path $env:LOCALAPPDATA "WindowsPowerShellMcp"
Write-Host "Broker log: $(Test-Path (Join-Path $brokerHome 'broker.log'))"
Write-Host "Audit log: $(Test-Path (Join-Path $brokerHome 'audit.jsonl'))"
Write-Host "Event log: $(Test-Path (Join-Path $brokerHome 'events.jsonl'))"
Write-Host "MCP HTTP adapter built: $(Test-Path (Join-Path $ProjectRoot 'apps/mcp-http/dist/server.js'))"
Write-Host "Shared MCP tools built: $(Test-Path (Join-Path $ProjectRoot 'packages/mcp-tools/dist/register-tools.js'))"
Write-Host "Shared broker protocol built: $(Test-Path (Join-Path $ProjectRoot 'packages/protocol/dist/index.js'))"
Write-Host ""
Write-Host "This diagnostic does not build or run tests." -ForegroundColor Cyan
