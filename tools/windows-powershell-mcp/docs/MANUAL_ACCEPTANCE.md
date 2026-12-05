# Manual Acceptance Checklist

This checklist is deliberately manual. Nothing in this project runs tests on push, pull request or a schedule. The GitHub Actions workflow is `workflow_dispatch` only. Do not report a step as passed until it has been run on a Windows machine.

## 1. Environment and build

From the repository root in PowerShell 7:

```powershell
.\tools\windows-powershell-mcp\scripts\doctor.ps1
.\tools\windows-powershell-mcp\scripts\start-broker.ps1
```

Expected:

- Node.js 22+ and .NET 8 SDK are available.
- Worker builds successfully.
- All npm workspaces build successfully.
- Broker reports the default named pipe and protocol v1.
- No test suite is started by the launcher.

## 2. Worker and broker smoke

In a second PowerShell 7 terminal:

```powershell
$token = & .\tools\windows-powershell-mcp\scripts\Get-BrokerToken.ps1
.\tools\windows-powershell-mcp\scripts\smoke-broker.ps1 -BrokerToken $token
```

Expected:

- Named-pipe authentication succeeds.
- A persistent session is created.
- The first command sets a global variable.
- The second command reads that variable and returns `42`.
- The session remains open after the smoke client disconnects.

## 3. ChatGPT Desktop STDIO adapter

- Add the MCP server configuration from [the STDIO adapter guide](../apps/mcp-stdio/README.md).
- Keep the shared broker running.
- Restart ChatGPT Desktop so it launches the STDIO adapter.
- Confirm `powershell_status` reports a connected worker.
- Create a session and run a simple command.
- Verify the session ID and variables persist between tool calls.

## 4. Custom desktop Streamable HTTP adapter

In another PowerShell 7 terminal:

```powershell
.\tools\windows-powershell-mcp\scripts\run-mcp-http.ps1
```

Expected endpoint:

```text
http://127.0.0.1:39420/mcp
```

Connect the custom desktop app with an MCP Streamable HTTP client and the DPAPI token. Keep the token in the native/main process only.

- Confirm unauthorized requests receive HTTP 401.
- Confirm a wrong Host or non-allowlisted Origin is rejected.
- Confirm the desktop app can list sessions created by ChatGPT Desktop.
- Run a variable read/write through the desktop adapter and verify it is visible from ChatGPT Desktop.

See [custom desktop integration](DESKTOP_INTEGRATION.md).

## 5. Two-way events

Publish an event from a persistent PowerShell MCP session:

```powershell
Send-McpEvent -Source "manual-check" -EventType "acceptance.passed" -Severity success -Payload @{ step = "events"; ok = $true }
```

Also verify the standalone publisher:

```powershell
.\tools\windows-powershell-mcp\scripts\Publish-McpEvent.ps1 -Source "manual-check" -EventType "standalone.acceptance" -Severity success -Payload @{ ok = $true }
```

Then:

- Read events through ChatGPT Desktop.
- Read the same event through the custom desktop adapter.
- Acknowledge it from one stable client identity.
- Confirm it remains pending for the other client until that client acknowledges it.
- Restart the broker and verify the event and acknowledgement state remain persisted.

## 6. Disconnect and restart behavior

- Start a long-running command and capture its job ID.
- Disconnect and reconnect the same adapter.
- Confirm the job can still be queried using that adapter's stable client ID.
- Restart the broker manually, or verify the optional Task Scheduler task relaunches it after an unexpected worker exit.
- Confirm durable events remain available.
- Confirm PowerShell sessions and in-memory job history are reported as lost; runspaces are not falsely claimed to have been restored.

## 7. Audit and security

- Confirm `%LOCALAPPDATA%\WindowsPowerShellMcp\audit.jsonl` receives operation records.
- Confirm records contain script hashes and byte counts, not raw script contents or output.
- Confirm broker and worker run as the logged-in user, not elevated.
- Confirm the HTTP adapter listens only on loopback.
- Confirm the named-pipe ACL hardening gap is understood before using this on a multi-user or untrusted machine.
- Confirm no token appears in logs, renderer JavaScript or URLs.

## 8. Optional background startup

Install and verify the per-user logon task only if desired:

```powershell
.\tools\windows-powershell-mcp\scripts\Install-BrokerStartup.ps1 -StartNow
.\tools\windows-powershell-mcp\scripts\Stop-Broker.ps1
.\tools\windows-powershell-mcp\scripts\Uninstall-BrokerStartup.ps1
```

## 9. Manual GitHub validation

Only when explicitly requested, open the repository's **Actions → Windows PowerShell MCP (Manual Only) → Run workflow**. That manual workflow builds all workspaces and runs the worker test project. No other trigger is permitted.
