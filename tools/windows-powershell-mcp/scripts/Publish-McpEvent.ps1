[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateLength(1, 128)]
    [string]$Source,

    [Parameter(Mandatory)]
    [ValidateLength(1, 128)]
    [string]$EventType,

    [ValidateSet("debug", "info", "success", "warning", "error")]
    [string]$Severity = "info",

    [hashtable]$Payload = @{},

    [string]$PipeName = "windows-powershell-mcp-v1"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$TokenHelper = Join-Path $PSScriptRoot "Get-BrokerToken.ps1"
$token = & $TokenHelper
$clientId = "ps-event-$PID-$([guid]::NewGuid().ToString('N'))"
$requestId = "event-$([guid]::NewGuid().ToString('N'))"

$pipe = [System.IO.Pipes.NamedPipeClientStream]::new(
    ".",
    $PipeName,
    [System.IO.Pipes.PipeDirection]::InOut,
    [System.IO.Pipes.PipeOptions]::Asynchronous
)
$reader = $null
$writer = $null
$utf8 = [System.Text.UTF8Encoding]::new($false)

function Send-JsonLine {
    param([hashtable]$Message)
    $writer.WriteLine(($Message | ConvertTo-Json -Depth 30 -Compress))
}

function Read-JsonLine {
    $line = $reader.ReadLine()
    if ($null -eq $line) {
        throw "Broker disconnected before returning an event response."
    }
    return $line | ConvertFrom-Json
}

try {
    $pipe.Connect(5000)
    $reader = [System.IO.StreamReader]::new($pipe, $utf8, $false, 4096, $true)
    $writer = [System.IO.StreamWriter]::new($pipe, $utf8, 4096, $true)
    $writer.AutoFlush = $true

    Send-JsonLine @{
        type = "auth"
        token = $token
        client_id = $clientId
    }
    $auth = Read-JsonLine
    if ($auth.type -ne "authenticated") {
        throw "Broker authentication failed: $($auth.error)"
    }

    Send-JsonLine @{
        id = $requestId
        type = "event.publish"
        payload = @{
            source = $Source
            event_type = $EventType
            severity = $Severity
            event_payload = $Payload
        }
    }

    $response = Read-JsonLine
    if ($response.type -eq "error") {
        throw "Event publication failed: $($response.error)"
    }
    if ($response.type -ne "response" -or -not $response.event) {
        throw "Broker returned an unexpected event response."
    }

    Write-Host "Published event $($response.event.eventId) (sequence $($response.event.sequence))." -ForegroundColor Green
    $response.event
}
finally {
    if ($writer) { $writer.Dispose() }
    if ($reader) { $reader.Dispose() }
    $pipe.Dispose()
}
