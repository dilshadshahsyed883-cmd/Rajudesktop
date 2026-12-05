# Broker IPC Protocol v1

This document defines the local protocol used by the MCP adapters to share one Windows PowerShell worker.

## Transport

- Windows Named Pipe: `\\.\pipe\windows-powershell-mcp-v1`
- Framing: UTF-8 JSON Lines (one JSON object per line, terminated by LF).
- Maximum client request frame: 1 MiB.
- Maximum worker response frame: 4 MiB.
- Maximum PowerShell sessions: 32.
- Maximum PowerShell output event: 64 KiB.
- Maximum output retained/emitted per job: 1 MiB.
- Maximum connected clients: 16.
- Authentication: first frame must be an `auth` message with the per-user DPAPI-protected bearer token.
- Protocol version: 1.

The broker is local-only. Do not expose the pipe over TCP or remote desktop forwarding.

## Authentication

Client sends:

```json
{"type":"auth","token":"<secret>","client_id":"chatgpt-desktop"}
```

Success:

```json
{"type":"authenticated","protocolVersion":1,"clientId":"<broker-client-id>"}
```

Authentication failure returns an error and closes the pipe. Unauthenticated connections time out after five seconds.

## Request envelope

Every authenticated request has an ID, operation type and optional object payload:

```json
{
  "id": "client-request-17",
  "type": "session.create",
  "payload": {
    "name": "build",
    "cwd": "D:\\Projects\\scenebuilder"
  }
}
```

The broker creates a private correlation ID before forwarding a request to the worker. It maps worker responses back to the original client request ID. Multiple requests may be in flight on one pipe.

## Supported operations

| Operation | Payload | Response behavior |
| --- | --- | --- |
| `session.create` | `name`, optional `cwd` | Worker response with session metadata |
| `session.list` | empty object | Worker response with session list |
| `session.close` | `session_id` | Worker response |
| `command.execute` | `session_id`, `script`, optional `timeout_ms` | `job.accepted`, zero or more `job.output`, then `job.completed` / `job.failed` |
| `command.cancel` | `job_id` | Worker response |
| `job.status` | `job_id` | Immediate retained job summary |
| `job.wait` | `job_id`, optional `timeout_ms` | Waits up to 60 seconds for terminal status |
| `job.output.read` | `job_id`, optional `after_sequence`, `limit` | Returns retained output events and cursor |
| `broker.status` | empty object | Worker health, connected clients and active-job count |
| `broker.capabilities` | empty object | Supported operation names |
| `broker.shutdown` | empty object | Gracefully flush and stop the broker (maintenance-only named-pipe control) |
| `event.publish` | `source`, `event_type`, optional `severity`, `event_payload` | Append a durable Windows-originated event |
| `event.read` | `after_sequence`, `limit` | Read unacknowledged events for this client identity |
| `event.wait` | `after_sequence`, `limit`, `timeout_ms` | Wait up to 60 seconds for unacknowledged events |
| `event.ack` | `event_id` | Acknowledge one event for this client identity |

Job history is in-memory and bounded to 50 retained records, 32 active jobs, 1,000 output events and 1 MiB of text per job. The worker also caps each runspace session collection at 32 and truncates oversized output events at 64 KiB. Older output is discarded first and the job reports `outputTruncated=true`. A broker restart loses session state and job history.

Events are appended to `%LOCALAPPDATA%\\WindowsPowerShellMcp\\events.jsonl` and survive broker restarts. Audit metadata is appended to `%LOCALAPPDATA%\\WindowsPowerShellMcp\\audit.jsonl`, rotating through five 10 MiB files. Audit records include client identity, action, outcome, session/job IDs, and SHA-256 plus byte length for submitted scripts; they never contain raw script text, command output or authentication tokens. A command is not dispatched if its submission audit cannot be written. Event acknowledgements are per stable client identity. The queue retains up to 2,000 events for 30 days, with 32 KB maximum payloads. The STDIO and HTTP adapters use stable default client IDs; a reconnect with the same ID replaces the stale pipe connection. Persistent runspaces can publish events with the built-in `Send-McpEvent` function; standalone scripts can use `scripts/Publish-McpEvent.ps1`.

Only the authenticated stable client identity that submitted a job may read, wait for or cancel that job. The adapters use `chatgpt-desktop` and `custom-desktop-app` identities; these are local trust-boundary labels, not separate Windows user accounts. Sessions are shared between authenticated clients in this initial local-user deployment.

## Worker message routing

Worker messages include a broker-generated `requestId`. The broker rewrites it to the client request `id` before forwarding.

A command execution produces:

1. `job.accepted`: broker-generated `jobId` and session ID.
2. `job.output`: ordered sequence number, stream name and text.
3. `job.completed`: structured execution result, including success, error/cancellation flags, native exit code when available and duration.
4. `job.failed`: worker-level failure before a structured execution result was available.
5. `event.publish` worker messages emitted by the runspace's `Send-McpEvent` function are persisted into the same durable event queue. The broker does not forward the raw worker event frame to clients; clients retrieve it through `event.read` / `event.wait`.

The broker stores output and terminal status even if the originating client disconnects. The STDIO and HTTP adapters send stable client identities during authentication, so reconnecting adapter instances can recover access to their retained jobs and event acknowledgements.

## Error handling

Errors are JSON line messages with the originating request ID when available. An unexpected worker exit fails all in-flight requests and marks active jobs `worker_lost`. The broker then flushes durable stores and exits nonzero; the optional per-user startup task can relaunch a clean worker. In-memory sessions and job history are still lost.

## Manual verification

Use `scripts/start-broker.ps1` in one terminal, then run `scripts/smoke-broker.ps1` in a second terminal with the DPAPI token. This is a manual smoke workflow only; it is never invoked by a commit, push or pull request.
