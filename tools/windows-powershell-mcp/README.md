# Windows PowerShell Two-Way MCP Bridge

A reusable, per-user Windows broker process that exposes persistent PowerShell sessions to multiple authorized local clients through the Model Context Protocol (MCP).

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
                           - Audit log
                           - Permission/approval policy (planned)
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
| Adapter to broker | Windows Named Pipes | Bearer-authenticated; explicit current-user-only ACL hardening pending |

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
│   ├── broker/                 # shared broker, job/event/audit stores
│   ├── mcp-stdio/              # ChatGPT Desktop
│   └── mcp-http/               # custom desktop apps
├── packages/
│   ├── protocol/               # authenticated named-pipe client
│   └── mcp-tools/              # shared MCP tool registrations
├── workers/
│   └── powershell-worker/      # persistent .NET / PowerShell runspaces
├── tests/
│   └── PowerShellWorker.Tests/
├── scripts/
│   ├── start-broker.ps1
│   ├── Start-BrokerBackground.ps1
│   ├── Install-BrokerStartup.ps1
│   ├── Stop-Broker.ps1
│   ├── Uninstall-BrokerStartup.ps1
│   ├── Get-BrokerToken.ps1
│   ├── run-mcp-stdio.ps1
│   ├── run-mcp-http.ps1
│   ├── Publish-McpEvent.ps1
│   ├── smoke-broker.ps1
│   └── doctor.ps1
└── docs/
    ├── BROKER_PROTOCOL.md
    ├── DESKTOP_INTEGRATION.md
    └── MANUAL_ACCEPTANCE.md
```

## Implemented MCP tool catalogue

### Sessions

- `powershell_session_create(name, cwd)`
- `powershell_session_list()`
- `powershell_session_close(session_id)`

### Execution and jobs

- `powershell_execute(session_id, script, timeout_ms)`
- `powershell_job_status(job_id)`
- `powershell_job_wait(job_id, timeout_ms)`
- `powershell_job_cancel(job_id)`
- `powershell_output_read(job_id, after_sequence, limit)`

### Events and diagnostics

- `powershell_events_read(after_sequence, limit)`
- `powershell_events_wait(after_sequence, limit, timeout_ms)`
- `powershell_event_ack(event_id)`
- `powershell_event_publish(source, event_type, severity, event_payload)`
- `powershell_status()`
- `powershell_capabilities()`

Both adapters expose the same tool set. Long-running commands return a job ID; output is read incrementally. Events are durable until acknowledged by the stable client identity or expired by retention policy.

Planned additions include session detail/interrupt tools, idempotent command submission, and an enforceable desktop approval workflow. These are not exposed in the current implementation.

## Internal communication envelope

Authentication is the first JSONL message on a named-pipe connection:

```json
{"type":"auth","token":"<DPAPI token>","client_id":"chatgpt-desktop"}
```

After authentication, a client request uses this shape:

```json
{
  "id": "client-request-17",
  "type": "command.execute",
  "payload": {
    "session_id": "ps_<id>",
    "script": "Get-Location",
    "timeout_ms": 60000
  }
}
```

The broker forwards a versioned worker envelope with a broker-generated correlation ID:

```json
{
  "version": 1,
  "id": "broker-request-id",
  "type": "command.execute",
  "payload": {
    "session_id": "ps_<id>",
    "job_id": "job_<id>",
    "script": "Get-Location",
    "timeout_ms": 60000
  }
}
```

Worker responses use `requestId` to correlate back to the original client request. Output events additionally carry a monotonically increasing per-job sequence number and a stream name (`stdout`, `stderr`, `information`, `warning`, `verbose`, `debug`, `progress` or `error`).

Job completion reports success separately from non-terminating PowerShell errors, and includes native process exit code when available. Do not infer success from printed text.

## Session and job behavior

- One command at a time per session; different sessions may execute concurrently.
- Variables, imported modules, environment changes and working directory persist within a session.
- The worker permits up to 32 persistent runspaces.
- A client disconnect does not terminate sessions or jobs. Stable adapter identities allow a reconnect to inspect retained jobs.
- Cancellation stops the active pipeline; it does not destroy the runspace unless recovery requires it.
- Each output event is capped at 64 KiB; each job emits/stores at most 2 MiB of output.
- Unexpected worker exit makes the broker fail pending jobs, flush durable logs and exit nonzero; the optional startup task can relaunch a clean worker. Broker restart marks in-memory sessions and job history as lost. Durable events and audit records survive.

Duplicate submissions are not yet protected by an idempotency key; callers must not blindly retry a command after an ambiguous disconnect.

## Security baseline and current limitations

- Run as the logged-in user, never as SYSTEM by default.
- The HTTP adapter binds to `127.0.0.1` and requires a random bearer token.
- The broker token is protected at rest with current-user Windows DPAPI.
- Audit records include client/action/outcome metadata and SHA-256 plus byte length for scripts; raw script text, output and tokens are not stored.
- Commands execute with the logged-in Windows user's full privileges. This is not a PowerShell sandbox, and the bridge does not elevate.
- Explicit current-user-only Named Pipe ACL hardening is still pending. Until it is implemented and manually verified, use this only on a trusted single-user Windows machine and do not expose the pipe to untrusted local users.
- Enforceable workspace boundaries and a desktop approval workflow for destructive/privileged operations are not implemented yet. Do not treat command-name blocklists as a security boundary; scripts can invoke commands indirectly.
- Bound script size, output size, execution time, sessions, active jobs and connected clients.

The intended permission tiers remain:

1. Read-only diagnostics.
2. Controlled file/project changes, builds and tests.
3. Sensitive operations such as deletion, service/registry/firewall changes or elevation, requiring explicit user approval.

These tiers are a design target, not an enforced policy in the current build.

## Event delivery

Persistent PowerShell sessions can call the built-in `Send-McpEvent -EventType ... -Payload @{ ... }` function. Standalone Windows scripts and desktop components can use `scripts/Publish-McpEvent.ps1`. The broker persists events with unique IDs, timestamps, source, type, severity and payload. MCP clients retrieve events with a cursor and acknowledge them.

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

- **Milestone 1:** persistent PowerShell worker, JSONL development harness, session/job lifecycle and a worker test project are committed. Tests are only run manually.
- The Windows Actions workflow is manual-only (`workflow_dispatch`); no automatic test runs occur on push or pull request.
- **Milestone 1:** persistent PowerShell 7 runspace worker, structured stream capture, cancellation, timeouts and session lifecycle are implemented. Runspaces are capped at 32; output is capped at 64 KiB per event and 2 MiB per job.
- **Milestone 2:** shared Node.js broker, authenticated Windows Named Pipe IPC, multi-client routing, bounded job history/output, job status/wait/read/cancel, worker readiness and graceful shutdown are implemented.
- **Milestone 3:** ChatGPT Desktop MCP STDIO adapter and shared PowerShell tool registrations are implemented.
- **Milestone 4:** custom desktop MCP Streamable HTTP adapter is implemented with loopback-only binding, bearer authentication, Host/Origin validation and shared broker access.
- **Milestone 5:** durable Windows event publishing, per-client event reads/acks, event waiting, stable client identities and reconnect handling are implemented. Persistent runspaces can publish events with the built-in `Send-McpEvent`; standalone scripts can use `scripts/Publish-McpEvent.ps1`.
- Durable rotating audit metadata is implemented for broker operations and command execution; script text and output are not stored. A command is not dispatched if its submission audit cannot be written.
- Manual startup builds the worker and all TypeScript workspaces without running tests. DPAPI token storage/retrieval, environment diagnostics and manual broker smoke workflow are under `scripts/`.
- Optional per-user Task Scheduler startup, background logs, stop and uninstall scripts are implemented. Remaining work: explicit Windows Named Pipe ACL hardening, enforceable command permission/approval policy, richer Windows event producer examples and end-to-end manual validation.
- Both MCP transport adapters are implemented in source, but have not yet been manually built, launched or connected to ChatGPT Desktop / the custom desktop application.
