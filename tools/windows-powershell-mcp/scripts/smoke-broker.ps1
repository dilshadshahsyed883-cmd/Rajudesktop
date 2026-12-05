[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$BrokerToken,
    [string]$PipeName = "windows-powershell-mcp-v1",
    [string]$WorkingDirectory = (Get-Location).Path
)

$ErrorActionPreference = "Stop"
$pipe = [System.IO.Pipes.NamedPipeClientStream]::new(
    ".",
    $PipeName,
    [System.IO.Pipes.PipeDirection]::InOut,
    [System.IO.Pipes.PipeOptions]::Asynchronous
)

$reader = $null
$writer = $null

function Send-JsonLine {
    param([hashtable]$Message)
    $writer.WriteLine(($Message | ConvertTo-Json -Depth 20 -Compress))
}

function Read-JsonLine {
    $line = $reader.ReadLine()
    if ($null -eq $line) {
        throw "Broker disconnected before returning a response."
    }
    return $line | ConvertFrom-Json
}

try {
    $pipe.Connect(5000)
    $reader = [System.IO.StreamReader]::new($pipe, [Text.Encoding]::UTF8, $false, 4096, $true)
    $writer = [System.IO.StreamWriter]::new($pipe, [Text.Encoding]::UTF8, 4096, $true)
    $writer.AutoFlush = $true

    Send-JsonLine @{ type = "auth"; token = $BrokerToken }
    $auth = Read-JsonLine
    if ($auth.type -ne "authenticated") {
        throw "Broker authentication failed."
    }
    Write-Host "Authenticated: $($auth.clientId)" -ForegroundColor Green

    Send-JsonLine @{
        id = "manual-session-create"
        type = "session.create"
        payload = @{ name = "manual-smoke"; cwd = $WorkingDirectory }
    }
    $sessionResponse = Read-JsonLine
    if ($sessionResponse.type -ne "response" -or -not $sessionResponse.success) {
        throw "Session creation failed: $($sessionResponse | ConvertTo-Json -Compress)"
    }
    $sessionId = $sessionResponse.session.sessionId
    Write-Host "Created persistent session: $sessionId" -ForegroundColor Green

    Send-JsonLine @{
        id = "manual-command-one"
        type = "command.execute"
        payload = @{
            session_id = $sessionId
            script = '$global:brokerSmokeValue = 41; Get-Location'
            timeout_ms = 30000
        }
    }

    $firstCompleted = $false
    while (-not $firstCompleted) {
        $message = Read-JsonLine
        if ($message.type -eq "job.output") {
            Write-Host "[$($message.stream)] $($message.text)"
        } elseif ($message.type -eq "job.completed") {
            if (-not $message.result.success) {
                throw "First command failed: $($message.result | ConvertTo-Json -Compress)"
            }
            $firstCompleted = $true
        } elseif ($message.type -eq "job.failed" -or $message.type -eq "error") {
            throw "First command failed: $($message | ConvertTo-Json -Compress)"
        }
    }

    Send-JsonLine @{
        id = "manual-command-two"
        type = "command.execute"
        payload = @{
            session_id = $sessionId
            script = '$global:brokerSmokeValue + 1'
            timeout_ms = 30000
        }
    }

    $secondCompleted = $false
    while (-not $secondCompleted) {
        $message = Read-JsonLine
        if ($message.type -eq "job.output") {
            Write-Host "[$($message.stream)] $($message.text)"
        } elseif ($message.type -eq "job.completed") {
            if (-not $message.result.success) {
                throw "Second command failed: $($message.result | ConvertTo-Json -Compress)"
            }
            $secondCompleted = $true
        } elseif ($message.type -eq "job.failed" -or $message.type -eq "error") {
            throw "Second command failed: $($message | ConvertTo-Json -Compress)"
        }
    }

    Write-Host "Manual broker smoke workflow completed. Verify the second command output is 42." -ForegroundColor Green
    Write-Host "Session left open to verify persistence and client-disconnect behavior."
}
finally {
    if ($writer) { $writer.Dispose() }
    if ($reader) { $reader.Dispose() }
    $pipe.Dispose()
}
