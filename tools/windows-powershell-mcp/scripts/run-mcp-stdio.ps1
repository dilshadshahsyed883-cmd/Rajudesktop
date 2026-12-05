[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$AdapterEntry = Join-Path $ProjectRoot "apps/mcp-stdio/dist/server.js"
$TokenHelper = Join-Path $PSScriptRoot "Get-BrokerToken.ps1"

if ($PSVersionTable.PSVersion.Major -lt 7) {
    throw "PowerShell 7 or newer is required."
}
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js 20 or newer is required."
}
if (-not (Test-Path $AdapterEntry)) {
    throw "MCP adapter is not built. Run scripts/start-broker.ps1 once to install dependencies and build the workspace."
}

$env:PS_MCP_BROKER_TOKEN = & $TokenHelper
if ([string]::IsNullOrWhiteSpace($env:PS_MCP_CLIENT_ID)) {
    $env:PS_MCP_CLIENT_ID = "chatgpt-desktop"
}
if ([string]::IsNullOrWhiteSpace($env:PS_MCP_BROKER_TOKEN)) {
    throw "Unable to retrieve the DPAPI-protected broker token."
}

node $AdapterEntry
if ($LASTEXITCODE -ne 0) {
    throw "MCP STDIO adapter exited with code $LASTEXITCODE."
}
