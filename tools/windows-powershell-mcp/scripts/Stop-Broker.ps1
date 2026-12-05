[CmdletBinding()]
param(
    [string]$PipeName = "windows-powershell-mcp-v1",
    [int]$ConnectTimeoutMs = 5000
)

$ErrorActionPreference = "Stop"
$TokenHelper = Join-Path $PSScriptRoot "Get-BrokerToken.ps1"
$BrokerToken = & $TokenHelper

if ([string]::IsNullOrWhiteSpace($BrokerToken)) {
    throw "Unable to retrieve the DPAPI-protected broker token."
}

$pipe = [System.IO.Pipes.NamedPipeClientStream]::new(
    ".",
    $PipeName,
    [System.IO.Pipes.PipeDirection]::InOut,
    [System.IO.Pipes.PipeOptions]::Asynchronous
)

$reader = $null
$writer = $null

try {
    $pipe.Connect($ConnectTimeoutMs)
    $pipe.ReadTimeout = 10_000
    $pipe.WriteTimeout = 10_000
    $reader = [System.IO.StreamReader]::new($pipe, [Text.Encoding]::UTF8, $false, 4096, $true)
    $writer = [System.IO.StreamWriter]::new($pipe, [Text.Encoding]::UTF8, 4096, $true)
    $writer.AutoFlush = $true

    $writer.WriteLine((@{
        type = "auth"
        token = $BrokerToken
        client_id = "maintenance-stop"
    } | ConvertTo-Json -Compress))

    $authLine = $reader.ReadLine()
    if (-not $authLine) {
        throw "Broker closed the pipe during authentication."
    }
    $auth = $authLine | ConvertFrom-Json
    if ($auth.type -ne "authenticated") {
        throw "Broker authentication failed."
    }

    $writer.WriteLine((@{
        id = "broker-shutdown-" + [guid]::NewGuid().ToString("N")
        type = "broker.shutdown"
        payload = @{}
    } | ConvertTo-Json -Depth 10 -Compress))

    $responseLine = $reader.ReadLine()
    if (-not $responseLine) {
        throw "Broker disconnected before confirming shutdown."
    }
    $response = $responseLine | ConvertFrom-Json
    if ($response.type -ne "response" -or $response.shuttingDown -ne $true) {
        throw "Broker did not confirm graceful shutdown: $responseLine"
    }

    Write-Host "Graceful broker shutdown requested. The worker will finish cleanup and flush durable logs."
}
catch [System.TimeoutException] {
    Write-Host "Broker is not running or did not accept the connection within $ConnectTimeoutMs ms."
}
catch [System.IO.IOException] {
    Write-Host "Broker is not running or its named pipe is unavailable."
}
finally {
    if ($writer) { $writer.Dispose() }
    if ($reader) { $reader.Dispose() }
    $pipe.Dispose()
}
