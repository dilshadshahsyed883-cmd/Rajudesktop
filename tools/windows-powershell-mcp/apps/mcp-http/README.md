# Custom Desktop MCP Streamable HTTP Adapter

This adapter exposes the shared Windows PowerShell broker over MCP Streamable HTTP. It binds only to `127.0.0.1`, requires a bearer token, validates Host and Origin headers, and never launches its own PowerShell worker.

## Requirements

- Windows 10/11.
- Node.js 22 or newer.
- Shared broker running.
- Workspace packages built by `scripts/start-broker.ps1`.

## Start manually

In a separate PowerShell 7 terminal, start the broker:

```powershell
.\tools\windows-powershell-mcp\scripts\start-broker.ps1
```

Then start the HTTP adapter:

```powershell
.\tools\windows-powershell-mcp\scripts\run-mcp-http.ps1
```

Default endpoint:

```text
http://127.0.0.1:39420/mcp
```

The adapter uses the same MCP tools as the ChatGPT STDIO adapter, including durable Windows event read/wait/ack and publish tools. Its default stable broker client identity is `custom-desktop-app`. It connects to the shared broker through the authenticated named pipe and uses the DPAPI-protected token retrieved by the wrapper.

## Configuration

- `PS_MCP_HTTP_PORT`: local port, default `39420`.
- `PS_MCP_PIPE_NAME`: broker named pipe override.
- `PS_MCP_ALLOWED_ORIGINS`: comma-separated additional exact origins. Default origins are `http://127.0.0.1:<port>` and `http://localhost:<port>`.

The server binds to loopback only. It rejects unexpected Host and Origin headers and requires `Authorization: Bearer <token>` for MCP requests. OPTIONS preflight is permitted only for an allowlisted origin.

## Security

This endpoint is for local desktop applications. Do not bind it to `0.0.0.0`, expose it through a reverse proxy, or forward it to the network. The token is DPAPI-protected at rest for the current Windows user. The bearer token does not replace the need for explicit Windows Named Pipe ACL hardening.


For a full Electron/custom desktop integration pattern, including DPAPI token handling and the two-way event flow, see [DESKTOP_INTEGRATION.md](../../docs/DESKTOP_INTEGRATION.md).
