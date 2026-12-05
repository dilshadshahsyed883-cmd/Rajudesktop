# Windows PowerShell Two-Way MCP Bridge

A reusable, per-user Windows service that exposes persistent PowerShell sessions to multiple authorized clients through the Model Context Protocol (MCP).

## Repository placement

This project lives at `tools/windows-powershell-mcp/` because it is a reusable developer utility, not one of the standalone desktop applications under `apps/`.

## Goals

- Connect ChatGPT Desktop through an MCP STDIO adapter.
- Connect authorized desktop applications through MCP Streamable HTTP.
- Share one broker and one session manager between both transports.
- Keep PowerShell sessions alive between commands.
- Support multiple independent sessions and concurrent jobs.
- Return structured stdout, stderr, errors, exit codes and job status.
- Publish Windows-originated events to connected clients and a durable event queue.
- Enforce per-user access, explicit approval for sensitive operations and an audit trail.

## Architecture

```text
ChatGPT Desktop
    | MCP STDIO
    v
stdio-adapter ----+
                  |
Custom Desktop    |      Windows MCP Broker
    |             +----> - Client/authentication registry
    | MCP Streamable HTTP  - Session manager
    v                      - Job manager
http-adapter -------------- - Event queue/router
                           - Permission and audit services
                                  |
                           Windows Named Pipes
                                  |
                           PowerShell worker host
                           (.NET + PowerShell SDK)
                                  |
                           Persistent PowerShell 7
                           runspaces / sessions
```

The broker is the sole owner of PowerShell sessions. Transport adapters must never create their own PowerShell workers. A client disconnect must not close a session or cancel a job.

### Transports

| Client | Transport | Endpoint |
| --- | --- | --- |
| ChatGPT Desktop | MCP STDIO | Local stdio adapter process |
| Custom desktop app | MCP Streamable HTTP | `http://127.0.0.1:<configured-port>/mcp` |
| Adapter to broker | Windows Named Pipes | Current-user-only pipe ACL |

HTTP must bind to loopback only and require a per-installation bearer token. Remote access is out of scope for the initial release.

## Technology choices

- TypeScript / Node.js: broker, MCP adapters, schemas, event routing and configuration.
- C# / .NET: PowerShell worker host and runspace lifecycle.
- Microsoft.PowerShell.SDK: persistent PowerShell 7 runspaces.
- MCP TypeScript SDK: standard MCP tools and transports.
- Windows Named Pipes: local adapter-to-broker IPC.
- JSONL: append-only local audit/event persistence, with bounded retention.

## Project structure

```text
tools/windows-powershell-mcp/
├── package.json
├── apps/
│   ├── broker/
│   ├── mcp-stdio/
│   └── mcp-http/
├── packages/
│   ├── protocol/
│   └── mcp-tools/
├── workers/
│   └── powershell-worker/
├── tests/
│   └── PowerShellWorker.Tests/
├── scripts/
│   ├── start-broker.ps1
│   ├── Get-BrokerToken.ps1
│   ├── run-mcp-stdio.ps1
│   ├── run-mcp-http.ps1
│   ├── Publish-McpEvent.ps1
│   ├── smoke-broker.ps1
│   └── doctor.ps1
└── docs/
    └── BROKER_PROTOCOL.md
```

## MCP tool catalogue

### Sessions

- `powershell_session_create(name, cwd)`
- `powershell_session_list(filters)`
- `powershell_session_info(session_id)`
- `powershell_session_close(session_id)`
- `powershell_session_interrupt(session_id)`

### Execution and jobs

- `powershell_execute(session_id, script, timeout_ms, idempotency_key)`
- `powershell_job_status(job_id)`
- `powershell_job_wait(job_id, timeout_ms)`
- `powershell_job_cancel(job_id)`
- `powershell_output_read(job_id, after_sequence, limit)`

### Events and diagnostics

- `powershell_events_read(after_cursor, limit)`
- `powershell_events_wait(timeout_ms)`
- `powershell_event_ack(event_id)`
- `powershell_status()`
- `powershell_capabilities()`

All tools must have strict input schemas. Long-running commands return a job ID; output is read incrementally. Events are durable until acknowledged or expired by retention policy.

## Internal communication envelope

All broker/worker messages use versioned JSON envelopes:

```json
{
  "version": 1,
  "type": "command.execute",
  "request_id": "req_<unique>",
  "client_id": "client_<id>",
  "session_id": "ps_<id>",
  "job_id": "job_<id>",
  "payload": {
    "script": "Get-Location",
    "timeout_ms": 60000
  }
}
```

Every message must include a protocol version, message type and correlation identifier. Output events additionally carry a monotonically increasing per-job sequence number and a stream name (`stdout`, `stderr`, `information`, `warning`, `verbose`, `debug` or `error`).

Job completion must report success separately from whether non-terminating PowerShell errors occurred, and include native process exit code when applicable. Do not infer success from printed text.

## Session and job behavior

- One command at a time per session; different sessions may execute concurrently.
- Variables, imported modules, environment changes and working directory persist within a session.
- A client disconnect does not terminate sessions or jobs.
- Cancellation stops the active pipeline; it must not destroy the runspace unless recovery requires it.
- Broker restart marks non-recoverable sessions as lost. Never claim a runspace was restored when its in-memory state was lost.
- Duplicate submissions with the same idempotency key must not execute twice.

## Security baseline

- Run as the logged-in user, never as SYSTEM by default.
- Use current-user-only Named Pipe ACLs.
- Bind HTTP to `127.0.0.1` and require a random bearer token.
- Store secrets using Windows DPAPI or Credential Manager.
- Apply workspace boundaries and explicit approvals for destructive or privileged actions.
- Do not treat command-name blocklists as a security boundary; scripts can invoke commands indirectly.
- Record client identity, session, command hash, timestamps, approval decisions and outcome in the audit log.
- Bound script size, output size, execution time and concurrent sessions.

Default permission tiers:

1. Read-only diagnostics.
2. Controlled file/project changes, builds and tests.
3. Sensitive operations such as deletion, service/registry/firewall changes or elevation, requiring explicit approval.

## Event delivery

Windows workers and desktop applications can publish events independently of a command request. The broker persists events with unique IDs, timestamps, source, type, severity and payload. MCP clients retrieve events with a cursor and acknowledge them.

Notifications may be used for connected clients where supported, but the durable event queue is authoritative. An idle ChatGPT conversation cannot be assumed to wake itself solely because a local event was published.

## Integration guides

- [Broker IPC protocol](docs/BROKER_PROTOCOL.md)
- [Custom desktop app integration](docs/DESKTOP_INTEGRATION.md)
- [Manual acceptance checklist](docs/MANUAL_ACCEPTANCE.md)
- [ChatGPT Desktop STDIO adapter](apps/mcp-stdio/README.md)

## Implementation milestones

1. PowerShell worker: persistent runspaces, structured streams, cancellation and lifecycle tests.
2. Broker: named-pipe IPC, session/job managers, concurrency and worker supervision.
3. ChatGPT adapter: STDIO transport and session/execution tools.
4. Desktop adapter: authenticated loopback Streamable HTTP and shared-session integration.
5. Events and security: durable event queue, acknowledgements, permissions and audit.
6. Packaging: per-user startup, installer/uninstaller, diagnostics and end-to-end tests.

## Acceptance criteria

- Both clients connect to the same broker and see authorized shared sessions.
- Variables and working directory persist between commands.
- Multiple sessions execute concurrently while each session remains serialized.
- Long-running jobs expose job IDs and incremental output.
- Windows-originated events can be read and acknowledged by either client.
- Disconnecting a client does not terminate work.
- Cancellation, timeouts, output limits and approval gates are tested.
- Broker restart reports lost in-memory sessions honestly.
- Unit, integration, security and stress tests pass.

## Testing policy

Testing for this app is **manual only**. GitHub Actions must not run tests on push, pull request, or a schedule. The workflow is started only through `workflow_dispatch`, and tests are run only when explicitly requested or manually started by the user. See [AGENTS.md](AGENTS.md).

## Current status

- **Milestone 1 implementation started:** persistent PowerShell worker, JSONL development harness, session/job lifecycle and initial automated tests are committed.
- The Windows Actions workflow is manual-only (`workflow_dispatch`); no automatic test runs occur on push or pull request.
- **Milestone 1:** persistent PowerShell 7 runspace worker, structured stream capture, cancellation, timeouts and session lifecycle are implemented. Runspaces are capped at 32; output is capped at 64 KiB per event and 2 MiB per job.
- **Milestone 2:** shared Node.js broker, authenticated Windows Named Pipe IPC, multi-client routing, bounded job history/output, job status/wait/read/cancel, worker readiness and graceful shutdown are implemented.
- **Milestone 3:** ChatGPT Desktop MCP STDIO adapter and shared PowerShell tool registrations are implemented.
- **Milestone 4:** custom desktop MCP Streamable HTTP adapter is implemented with loopback-only binding, bearer authentication, Host/Origin validation and shared broker access.
- **Milestone 5:** durable Windows event publishing, per-client event reads/acks, event waiting, stable client identities and reconnect handling are implemented. PowerShell can publish events using `scripts/Publish-McpEvent.ps1`.
- Durable rotating audit metadata is implemented for broker operations and command execution; script text and output are not stored. A command is not dispatched if its submission audit cannot be written.
- Manual startup builds the worker and all TypeScript workspaces without running tests. DPAPI token storage/retrieval, environment diagnostics and manual broker smoke workflow are under `scripts/`.
- Optional per-user Task Scheduler startup, background logs, stop and uninstall scripts are implemented. Remaining work: explicit Windows Named Pipe ACL hardening, enforceable command permission/approval policy, richer Windows event producer examples and end-to-end manual validation.
- Both MCP transport adapters are implemented in source, but have not yet been manually built, launched or connected to ChatGPT Desktop / the custom desktop application.
