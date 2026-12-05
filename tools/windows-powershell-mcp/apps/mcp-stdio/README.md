# ChatGPT Desktop MCP STDIO Adapter

This adapter exposes the shared Windows PowerShell broker as a local MCP server over STDIO using the MCP SDK v2 `serveStdio` entry, which negotiates modern and legacy MCP clients. It does not launch a PowerShell worker; all execution is routed through the single shared broker.

## Requirements

- Windows 10/11.
- Node.js 22 or newer.
- Broker already running through `scripts/start-broker.ps1`.
- Workspace packages built by the broker launcher.

## Tools exposed

- `powershell_session_create`
- `powershell_session_list`
- `powershell_session_close`
- `powershell_execute`
- `powershell_job_status`
- `powershell_job_wait`
- `powershell_output_read`
- `powershell_job_cancel`
- `powershell_status`
- `powershell_capabilities`
- `powershell_events_read`
- `powershell_events_wait`
- `powershell_event_ack`
- `powershell_event_publish`

Execution is asynchronous: `powershell_execute` returns a job ID after the broker accepts the command. Follow it with job status/wait/output tools. The job continues if the MCP STDIO client disconnects.

## Run manually

First start the shared broker in another PowerShell 7 terminal:

```powershell
.\tools\windows-powershell-mcp\scripts\start-broker.ps1
```

Then start the adapter:

```powershell
.\tools\windows-powershell-mcp\scripts\run-mcp-stdio.ps1
```

The wrapper retrieves the current-user DPAPI-protected broker token and places it in the adapter process environment. It does not print the token.

## ChatGPT Desktop MCP configuration example

Use the absolute path to PowerShell 7 and the wrapper script in your local MCP server configuration:

```json
{
  "mcpServers": {
    "windows-powershell": {
      "command": "pwsh.exe",
      "args": [
        "-NoLogo",
        "-NoProfile",
        "-File",
        "C:\\path\\to\\Rajudesktop\\tools\\windows-powershell-mcp\\scripts\\run-mcp-stdio.ps1"
      ]
    }
  }
}
```

Windows-originated events can be published with `scripts/Publish-McpEvent.ps1` and retrieved/acknowledged through the event tools. The adapter uses the stable client ID `chatgpt-desktop` by default so job ownership and event acknowledgements survive a process reconnect.

The broker must be running before ChatGPT starts this adapter. The wrapper assigns the stable client identity `chatgpt-desktop`, allowing a reconnect to resume access to retained jobs and event acknowledgements. The adapter writes protocol traffic only to stdout; diagnostics go to stderr.

## Security

The adapter runs PowerShell commands as the current Windows user through the broker. It does not request elevation. Protect the DPAPI token and do not expose the local pipe to untrusted processes.
