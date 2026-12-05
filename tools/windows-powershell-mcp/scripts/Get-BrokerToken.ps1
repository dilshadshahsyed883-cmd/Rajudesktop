[CmdletBinding()]
param(
    [string]$TokenPath = (Join-Path $env:LOCALAPPDATA "WindowsPowerShellMcp/broker-token.dpapi")
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $TokenPath)) {
    throw "Broker token is not provisioned. Start the broker once with scripts/start-broker.ps1."
}

$protectedToken = (Get-Content -LiteralPath $TokenPath -Raw).Trim()
$secureToken = ConvertTo-SecureString -String $protectedToken
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)

try {
    [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
}
