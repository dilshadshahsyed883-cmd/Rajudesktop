# Windows MCP Broker

The broker is the shared owner of the PowerShell worker process. ChatGPT's STDIO adapter and the custom desktop application's HTTP adapter connect to this broker; neither adapter may start a worker directly.

## Requirements

- Windows 10/11 or Windows Server.
- Node.js 20 or newer.
- .NET 8 SDK.
- The PowerShell worker project in `workers/powershell-worker`.

## Configure and start

Set a per-user random secret in the environment before launching the broker:

```powershell
$env:PS_MCP_BROKER_TOKEN = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
npm install --prefix tools/windows-powershell-mcp/apps/broker
npm run start --prefix tools/windows-powershell-mcp/apps/broker
```

The default pipe is:

```text
\\.\pipe\windows-powershell-mcp-v1
```

Optional settings:

- `PS_MCP_PIPE_NAME`: override the named pipe path.
- `PS_MCP_BROKER_TOKEN`: required shared client authentication secret (minimum 32 UTF-8 bytes).
- `PS_MCP_WORKER_PROJECT`: override the worker project path.
- `PS_MCP_WORKER_DLL`: launch a prebuilt worker DLL instead of `dotnet run`.
- `PS_MCP_DOTNET_HOST`: override the dotnet executable.
- `PS_MCP_WORKER_CONFIGURATION`: worker build configuration; defaults to `Release`.

The same token must be supplied to each trusted adapter. Never print it or commit it to the repository. Persistent DPAPI-backed token provisioning and Windows service installation are later packaging work.

## IPC handshake

Each client opens the named pipe and sends one JSON line:

```json
{"type":"auth","token":"<shared-secret>"}
```

The broker replies with `authenticated` or closes the connection. Every subsequent request is one JSON object per line:

```json
{"id":"req-1","type":"session.create","payload":{"name":"desktop","cwd":"C:\\Projects"}}
{"id":"req-2","type":"command.execute","payload":{"session_id":"ps_<id>","script":"Get-Location","timeout_ms":60000}}
```

The broker forwards requests to its single worker and returns `job.accepted`, `job.output`, and `job.completed` messages using the original client request ID. A request can produce multiple lines. A client must continue reading until the terminal message.

Supported broker requests in this milestone:

- `session.create`
- `session.list`
- `session.close`
- `command.execute`
- `command.cancel`

Each session serializes its commands in the worker. Different sessions can run concurrently. The broker limits clients to 16 and request lines to 1 MB. Only the client that started a job may cancel it.

## Lifecycle

- The broker starts one worker process.
- All authenticated clients share that worker and its sessions.
- Disconnecting a client does not cancel its jobs or close sessions.
- If the worker exits, the broker reports pending work as failed and sessions are considered lost.
- Broker shutdown requests graceful worker shutdown; live in-memory sessions are not persisted.

## Security notes

The bearer token is an application-level authentication layer. It does not replace a restrictive Windows Named Pipe ACL. The broker is a per-user process and must not run as SYSTEM. Do not expose this pipe remotely. HTTP adapter authentication and DPAPI token storage are future milestones.
