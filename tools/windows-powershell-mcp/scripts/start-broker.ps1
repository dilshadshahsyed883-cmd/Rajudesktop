[CmdletBinding()]
param(
    [string]$BrokerToken = $env:PS_MCP_BROKER_TOKEN
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BrokerDirectory = Join-Path $ProjectRoot "apps/broker"
$WorkerProject = Join-Path $ProjectRoot "workers/powershell-worker/PowerShellWorker.csproj"
$TokenDirectory = Join-Path $env:LOCALAPPDATA "WindowsPowerShellMcp"
$TokenPath = Join-Path $TokenDirectory "broker-token.dpapi"

if ($PSVersionTable.PSVersion.Major -lt 7) {
    throw "PowerShell 7 or newer is required."
}

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js 22 or newer is required. Install Node.js and reopen PowerShell."
}

$nodeVersion = [version]((node --version).TrimStart("v"))
if ($nodeVersion.Major -lt 22) {
    throw "Node.js 22 or newer is required. Detected $nodeVersion."
}

if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw ".NET 8 SDK is required to launch the PowerShell worker."
}

if ([string]::IsNullOrWhiteSpace($BrokerToken)) {
    if (Test-Path $TokenPath) {
        $BrokerToken = & (Join-Path $PSScriptRoot "Get-BrokerToken.ps1")
    } else {
        $BrokerToken = [Convert]::ToBase64String(
            [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
        )
        Write-Host "Generated a new per-user broker token."
    }
}

if ([Text.Encoding]::UTF8.GetByteCount($BrokerToken) -lt 32) {
    throw "Broker token must contain at least 32 UTF-8 bytes."
}

# Protect the shared client secret with Windows DPAPI for the current user.
New-Item -ItemType Directory -Path $TokenDirectory -Force | Out-Null
$secureToken = ConvertTo-SecureString $BrokerToken -AsPlainText -Force
$protectedToken = ConvertFrom-SecureString $secureToken
Set-Content -LiteralPath $TokenPath -Value $protectedToken -NoNewline

$env:PS_MCP_BROKER_TOKEN = $BrokerToken
$env:PS_MCP_WORKER_PROJECT = $WorkerProject

Write-Host "Building the PowerShell worker (no tests are run)..."
dotnet build $WorkerProject --configuration Release --nologo --verbosity minimal
if ($LASTEXITCODE -ne 0) {
    throw "PowerShell worker build failed with exit code $LASTEXITCODE."
}

$env:PS_MCP_WORKER_DLL = Join-Path (Split-Path -Parent $WorkerProject) "bin/Release/net8.0/PowerShellWorker.dll"
if (-not (Test-Path $env:PS_MCP_WORKER_DLL)) {
    throw "Worker DLL was not produced at $env:PS_MCP_WORKER_DLL."
}

$McpServerPackage = Join-Path $ProjectRoot "node_modules/@modelcontextprotocol/server"
$McpNodePackage = Join-Path $ProjectRoot "node_modules/@modelcontextprotocol/node"
$SharedProtocolPackage = Join-Path $ProjectRoot "node_modules/@windows-powershell-mcp/protocol"
$SharedToolsPackage = Join-Path $ProjectRoot "node_modules/@windows-powershell-mcp/mcp-tools"
if (-not (Test-Path $McpServerPackage) -or
    -not (Test-Path $McpNodePackage) -or
    -not (Test-Path $SharedProtocolPackage) -or
    -not (Test-Path $SharedToolsPackage)) {
    Write-Host "Installing MCP workspace dependencies..."
    npm install --prefix $ProjectRoot
    if ($LASTEXITCODE -ne 0) {
        throw "npm install failed with exit code $LASTEXITCODE."
    }
}

Write-Host "Building shared MCP workspace (no tests are run)..."
npm run build --prefix $ProjectRoot
if ($LASTEXITCODE -ne 0) {
    throw "Broker TypeScript build failed with exit code $LASTEXITCODE."
}

Write-Host "Starting shared Windows MCP broker..."
Write-Host "Pipe: \\.\pipe\windows-powershell-mcp-v1"
Write-Host "DPAPI token: $TokenPath"
npm run start --prefix $BrokerDirectory
if ($LASTEXITCODE -ne 0) {
    throw "Broker exited with code $LASTEXITCODE."
}
