# Custom Desktop App Integration

This guide connects a local desktop application to the shared PowerShell MCP broker. The desktop application uses the loopback Streamable HTTP adapter; ChatGPT Desktop uses the separate STDIO adapter. Both adapters route to the same broker and the same persistent PowerShell worker.

## Local service topology

```text
ChatGPT Desktop
  └─ MCP STDIO ──┐
                 │
Custom desktop   │
  └─ MCP HTTP ───┤
                 ▼
      Windows Named Pipe Broker
                 │
                 ▼
       Persistent PowerShell Worker
                 │
                 ▼
        Per-user PowerShell runspaces
```

The HTTP adapter is not a second worker. It is a transport adapter for the same broker used by ChatGPT Desktop.

## Start services

Start the broker in a PowerShell 7 terminal:

```powershell
.\tools\windows-powershell-mcp\scripts\start-broker.ps1
```

Start the desktop HTTP adapter in a second terminal:

```powershell
.\tools\windows-powershell-mcp\scripts\run-mcp-http.ps1
```

The endpoint is:

```text
http://127.0.0.1:39420/mcp
```

The port can be changed with `PS_MCP_HTTP_PORT`.

## Desktop application's MCP connection

Use an MCP client that supports Streamable HTTP. Configure it with:

- URL: `http://127.0.0.1:39420/mcp`
- HTTP header: `Authorization: Bearer <DPAPI token>`
- Stable broker identity: `custom-desktop-app` (assigned by the adapter)
- Transport: MCP Streamable HTTP, not a plain REST endpoint

Retrieve the current user's token from the Electron main process (or another trusted native host):

```powershell
.\tools\windows-powershell-mcp\scripts\Get-BrokerToken.ps1
```

A desktop application's main process can launch PowerShell 7 with this script and capture its standard output. Keep the token in main-process memory only. Do not place it in renderer JavaScript, localStorage, logs, URLs, command-line arguments, or web content. Do not expose a general-purpose token retrieval IPC method to untrusted renderer content.

The HTTP adapter already binds only to `127.0.0.1`, checks Host and Origin headers, and requires the bearer token. A main-process MCP client normally makes requests without a browser Origin header. If a renderer-originated request is unavoidable, add only that exact origin through `PS_MCP_ALLOWED_ORIGINS` and keep all privileged operations behind a narrow, validated main-process IPC bridge.

## Shared capabilities

Both MCP adapters expose the same tools:

- Persistent session create/list/close.
- PowerShell execution with a job ID.
- Job status, wait, output retrieval and cancellation.
- Durable event publish/read/wait/ack.
- Broker health and capability discovery.

A session created through one adapter can be used through the other adapter. The session runspace is shared by the broker.

## Two-way event flow

PowerShell commands inside a persistent MCP session can publish events directly:

```powershell
Send-McpEvent -Source "my-desktop-app" -EventType "task.completed" -Severity success -Payload @{ taskId = "task-123"; result = "ok" }
```

Standalone Windows scripts that are not running inside a broker session can use `scripts/Publish-McpEvent.ps1`. Either MCP client can read and acknowledge events. Events are stored per Windows user and survive broker restarts. An idle ChatGPT conversation cannot be assumed to wake automatically when a local event arrives; the event is available the next time the client reads or waits for events.

## Optional background startup

Install the per-user Task Scheduler entry if the broker should start at interactive logon:

```powershell
.\tools\windows-powershell-mcp\scripts\Install-BrokerStartup.ps1 -StartNow
```

This runs with the logged-in user's limited privileges and uses that user's DPAPI token. It does not install a Windows service or elevate. See the broker README for stop and uninstall commands.
