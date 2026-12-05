# PowerShell Worker

This is the first executable component of the Windows PowerShell Two-Way MCP Bridge.

## Requirements

- Windows 10/11 or Windows Server with .NET 8 runtime/SDK.
- NuGet access to restore `Microsoft.PowerShell.SDK` 7.4.6.

The worker hosts PowerShell through the SDK. It does not shell out to a new `pwsh.exe` for every command; each session owns a persistent runspace.

## Build and test

From the repository root:

```powershell
dotnet build tools/windows-powershell-mcp/workers/powershell-worker/PowerShellWorker.csproj -c Release
dotnet test tools/windows-powershell-mcp/tests/PowerShellWorker.Tests/PowerShellWorker.Tests.csproj -c Release
```

## JSON Lines development protocol

The executable currently exposes a newline-delimited JSON protocol over stdin/stdout. This is a worker harness for development and integration testing; stdout is reserved for protocol messages.

Create a session:

```json
{"id":"req-1","type":"session.create","payload":{"name":"dev","cwd":"C:\\Projects"}}
```

Execute a command in that persistent session:

```json
{"id":"req-2","type":"command.execute","payload":{"session_id":"ps_<returned-id>","job_id":"job-1","script":"$global:answer = 42; Get-Location","timeout_ms":30000}}
```

The worker first emits `job.accepted`, then zero or more `job.output` events, followed by `job.completed`. Output events carry increasing sequence numbers for each job.

List sessions:

```json
{"id":"req-3","type":"session.list","payload":{}}
```

Cancel a running job:

```json
{"id":"req-4","type":"command.cancel","payload":{"job_id":"job-1"}}
```

Close a session:

```json
{"id":"req-5","type":"session.close","payload":{"session_id":"ps_<returned-id>"}}
```

Stop the worker:

```json
{"id":"req-6","type":"worker.shutdown","payload":{}}
```

## Current implementation boundaries

- Persistent runspaces, independent sessions, per-session command serialization, cross-session concurrency, stream capture, timeout and cancellation are implemented in this milestone.
- The JSONL host is a development harness. The shared broker and authenticated Windows Named Pipe transport are later milestones.
- The worker runs with the current user's privileges. It does not self-elevate.
- This worker is not yet exposed to ChatGPT or the desktop application; MCP adapters are not implemented yet.
