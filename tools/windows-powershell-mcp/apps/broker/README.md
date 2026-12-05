# Windows MCP Broker

The broker is the shared owner of the PowerShell worker process. ChatGPT's STDIO adapter and the custom desktop application's HTTP adapter connect to this broker; neither adapter may start a worker directly.

## Requirements

- Windows 10/11 or Windows Server.
- Node.js 24 or newer.
- .NET 8 SDK.
- PowerShell worker project in `workers/powershell-worker`.

## Start the broker

From a PowerShell 7 terminal, run:

```powershell
.\tools\windows-powershell-mcp\scripts\start-broker.ps1
```

The launcher builds the worker (without running tests), installs broker dependencies if needed, and starts the broker. On first start it generates a random 256-bit token and protects it with current-user Windows DPAPI under:

```text
%LOCALAPPDATA%\WindowsPowerShellMcp\broker-token.dpapi
```

Subsequent starts reuse that token. To retrieve it for a trusted local adapter or the manual smoke script:

```powershell
$env:PS_MCP_BROKER_TOKEN = & .\tools\windows-powershell-mcp\scripts\Get-BrokerToken.ps1
```

The helper decrypts the token for the current Windows user only. Do not print it, commit it, or share it with untrusted clients.

The start script installs broker npm dependencies if they are missing, then launches the broker. It does not run tests.

## Configuration

- `PS_MCP_PIPE_NAME`: override the named pipe path.
- `PS_MCP_BROKER_TOKEN`: shared client authentication secret (minimum 32 UTF-8 bytes).
- `PS_MCP_WORKER_PROJECT`: override the worker project path.
- `PS_MCP_WORKER_DLL`: launch a prebuilt worker DLL instead of `dotnet run`.
- `PS_MCP_DOTNET_HOST`: override the dotnet executable.
- `PS_MCP_WORKER_CONFIGURATION`: worker build configuration; defaults to `Release`.

Default pipe:

```text
\\.\pipe\windows-powershell-mcp-v1
```

## IPC handshake

Each client opens the named pipe and sends one JSON line:

```json
{"type":"auth","token":"<shared-secret>","client_id":"chatgpt-desktop"}
```

The broker replies with `authenticated` or closes the connection. Every subsequent request is one JSON object per line:

```json
{"id":"req-1","type":"session.create","payload":{"name":"desktop","cwd":"C:\\Projects"}}
{"id":"req-2","type":"command.execute","payload":{"session_id":"ps_<id>","script":"Get-Location","timeout_ms":60000}}
```

The broker forwards requests to its single worker and returns `job.accepted`, `job.output`, and `job.completed` messages using the original client request ID. A request can produce multiple lines. A client must continue reading until the terminal message.

Supported requests:

- `session.create`
- `session.list`
- `session.close`
- `command.execute`
- `command.cancel`
- `job.status`
- `job.wait`
- `job.output.read`
- `broker.status`
- `broker.capabilities`
- `event.publish`
- `event.read`
- `event.wait`
- `event.ack`

Events are stored in `%LOCALAPPDATA%\\WindowsPowerShellMcp\\events.jsonl`, survive broker restarts, and are acknowledged independently for each stable client identity. Broker audit metadata is stored in `%LOCALAPPDATA%\\WindowsPowerShellMcp\\audit.jsonl` with four rotated backups (five 10 MiB files maximum). Audit records contain operation metadata and script SHA-256/byte length, not raw scripts or output. Command submission fails closed if its audit entry cannot be appended. The queue retains up to 10,000 events for 30 days, with a 64 KB payload limit. Use the built-in `Send-McpEvent -EventType <type> -Payload @{ ... }` function inside any persistent PowerShell session. Standalone PowerShell processes can use `scripts/Publish-McpEvent.ps1`. Do not put secrets in event payloads.

Job status and output are retained in broker memory (up to 500 recent jobs, 64 active jobs, and bounded output per job). A broker restart loses this in-memory history. `job.wait` waits for a terminal state, not merely the first output event.

Each session serializes its commands in the worker. Different sessions can run concurrently. The worker limits the broker to 32 persistent runspaces, 64 KiB per output event and 2 MiB total output per job. The broker limits clients to 16 and request lines to 1 MB. Only the stable client identity that started a job may read, wait for or cancel it. The STDIO and HTTP launchers assign stable identities so reconnects can resume access to retained jobs.

## Optional per-user background startup

To start the broker automatically when the current Windows user logs on, register a Task Scheduler task (limited privileges, interactive logon only):

```powershell
.\tools\windows-powershell-mcp\scripts\Install-BrokerStartup.ps1 -StartNow
```

The task launches the broker in the background and writes logs to:

- `%LOCALAPPDATA%\WindowsPowerShellMcp\broker.log`
- `%LOCALAPPDATA%\WindowsPowerShellMcp\broker-token.dpapi`
- `%LOCALAPPDATA%\WindowsPowerShellMcp\events.jsonl`
- `%LOCALAPPDATA%\WindowsPowerShellMcp\audit.jsonl`

Request a graceful broker shutdown (works for foreground or background broker):

```powershell
.\tools\windows-powershell-mcp\scripts\Stop-Broker.ps1
```

Remove the startup task:

```powershell
.\tools\windows-powershell-mcp\scripts\Uninstall-BrokerStartup.ps1
```

The startup task is optional and is never installed automatically. A foreground broker can still be started with `start-broker.ps1`; use `Stop-Broker.ps1` for a graceful stop or Ctrl+C as a fallback.

## Manual smoke workflow

Start the broker in one terminal. In a second PowerShell 7 terminal:

```powershell
$token = & .\tools\windows-powershell-mcp\scripts\Get-BrokerToken.ps1
.\tools\windows-powershell-mcp\scripts\smoke-broker.ps1 -BrokerToken $token
```

This manually verifies authentication, session creation, command execution, output routing and variable persistence. It intentionally leaves the session open. This script is never run automatically.

## Lifecycle

- The broker starts one worker process.
- All authenticated clients share that worker and its sessions.
- Disconnecting a client does not cancel its jobs or close sessions.
- If the worker exits unexpectedly, the broker fails pending work, flushes durable logs, and exits with code 1. The optional per-user Task Scheduler task can then start a clean broker/worker process.
- A worker restart never restores in-memory runspaces or job history. Durable events and audit records survive.
- Normal broker shutdown requests graceful worker shutdown; live in-memory sessions are not persisted.

## Security notes

The bearer token is an application-level authentication layer. It does not replace a restrictive Windows Named Pipe ACL. The broker is a per-user process and must not run as SYSTEM. Do not expose this pipe remotely. The token is DPAPI-protected at rest for the current user. A later hardening pass must set and verify an explicit current-user-only pipe ACL before production use.

## Testing policy

Testing is manual only. No push, pull-request or scheduled test triggers are permitted. See the project-level `AGENTS.md`.
