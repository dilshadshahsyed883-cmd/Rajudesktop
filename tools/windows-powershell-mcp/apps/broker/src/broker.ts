import { createServer, type Server, type Socket } from "node:net";
import { createHash, randomUUID, timingSafeEqual } from "node:crypto";
import { StringDecoder } from "node:string_decoder";
import { WorkerClient } from "./worker-client.js";
import { JobStore } from "./job-store.js";
import { EventStore, type EventSeverity } from "./event-store.js";
import { AuditStore } from "./audit-store.js";
import {
  DEFAULT_PIPE_NAME,
  MAX_CLIENTS,
  MAX_CLIENT_LINE_BYTES,
  PROTOCOL_VERSION,
  getRequiredString,
  getTimeoutMs,
  isRecord,
  type ClientEnvelope,
  type PendingRequest,
  type WorkerEnvelope
} from "./protocol.js";

interface ClientState {
  connectionId: string;
  clientId: string;
  socket: Socket;
  authenticated: boolean;
  decoder: StringDecoder;
  buffered: string;
}

class WindowsMcpBroker {
  private readonly pipeName = process.env.PS_MCP_PIPE_NAME ?? DEFAULT_PIPE_NAME;
  private readonly token = process.env.PS_MCP_BROKER_TOKEN ?? "";
  private readonly worker = new WorkerClient();
  private readonly clients = new Map<string, ClientState>();
  private readonly pending = new Map<string, PendingRequest>();
  private readonly jobs = new JobStore();
  private readonly events = new EventStore();
  private readonly audit = new AuditStore();
  private server: Server | undefined;
  private stopping = false;

  async start(): Promise<void> {
    if (process.platform !== "win32") {
      throw new Error("The Windows MCP broker requires Windows Named Pipes.");
    }
    if (Buffer.byteLength(this.token, "utf8") < 32) {
      throw new Error(
        "PS_MCP_BROKER_TOKEN must be set to a random secret of at least 32 bytes."
      );
    }

    await this.events.initialize();
    await this.audit.initialize();

    this.worker.on("message", (message: WorkerEnvelope) => this.routeWorkerMessage(message));
    this.worker.on("diagnostic", (message: string) => {
      process.stderr.write(`[powershell-worker] ${message}\n`);
    });
    this.worker.on("workerError", (error: Error) => {
      process.stderr.write(`[powershell-worker:error] ${error.message}\n`);
    });
    this.worker.on("exit", details => {
      process.stderr.write(
        `[powershell-worker:exit] ${JSON.stringify(details)}; active sessions are lost.\\n`
      );
      this.failPending("PowerShell worker stopped. Active sessions have been lost.");
      if (!this.stopping) {
        void this.stop().finally(() => {
          process.stderr.write(
            "[windows-mcp-broker] exiting with code 1 so the optional startup task can restart a clean worker.\\n"
          );
          process.exit(1);
        });
      }
    });

    await this.worker.start();

    this.server = createServer(socket => this.acceptClient(socket));
    await new Promise<void>((resolveListen, rejectListen) => {
      this.server!.once("error", rejectListen);
      this.server!.listen(this.pipeName, () => {
        this.server!.off("error", rejectListen);
        resolveListen();
      });
    });

    process.stderr.write(
      `[windows-mcp-broker] listening on ${this.pipeName}; protocol v${PROTOCOL_VERSION}\n`
    );
  }

  async stop(): Promise<void> {
    if (this.stopping) return;
    this.stopping = true;

    for (const client of this.clients.values()) client.socket.destroy();
    this.clients.clear();

    if (this.server?.listening) {
      await new Promise<void>(resolveClose => this.server!.close(() => resolveClose()));
    }
    await this.worker.shutdown();
    await this.events.flush();
    await this.audit.flush();
  }

  private acceptClient(socket: Socket): void {
    if (this.clients.size >= MAX_CLIENTS) {
      socket.end(JSON.stringify({ type: "error", error: "Maximum client count reached." }) + "\n");
      return;
    }

    socket.setNoDelay(true);
    socket.setTimeout(5_000);
    const connectionId = randomUUID();
    const state: ClientState = {
      connectionId,
      clientId: connectionId,
      socket,
      authenticated: false,
      decoder: new StringDecoder("utf8"),
      buffered: ""
    };

    this.clients.set(state.connectionId, state);

    socket.on("data", chunk => {
      state.buffered += state.decoder.write(chunk);

      let newlineIndex: number;
      while ((newlineIndex = state.buffered.indexOf("\n")) >= 0) {
        const line = state.buffered.slice(0, newlineIndex).replace(/\r$/, "");
        state.buffered = state.buffered.slice(newlineIndex + 1);
        if (Buffer.byteLength(line, "utf8") > MAX_CLIENT_LINE_BYTES) {
          this.writeClient(state, {
            type: "error",
            protocolVersion: PROTOCOL_VERSION,
            error: "Request line exceeds the 1 MB limit."
          });
          socket.destroy();
          return;
        }
        if (line.trim().length > 0) void this.handleClientLine(state, line);
      }

      if (Buffer.byteLength(state.buffered, "utf8") > MAX_CLIENT_LINE_BYTES) {
        this.writeClient(state, {
          type: "error",
          protocolVersion: PROTOCOL_VERSION,
          error: "Request line exceeds the 1 MB limit."
        });
        socket.destroy();
      }
    });

    socket.on("end", () => {
      state.buffered += state.decoder.end();
      this.clients.delete(state.connectionId);
    });
    socket.on("close", () => this.clients.delete(state.connectionId));
    socket.on("error", error => {
      process.stderr.write(`[client:${state.clientId}] ${error.message}\n`);
      this.clients.delete(state.connectionId);
    });
  }

  private async handleClientLine(state: ClientState, line: string): Promise<void> {
    let parsed: unknown;
    try {
      parsed = JSON.parse(line);
    } catch {
      this.writeClient(state, {
        type: "error",
        protocolVersion: PROTOCOL_VERSION,
        error: "Invalid JSON request."
      });
      return;
    }

    if (!isRecord(parsed)) {
      this.writeClient(state, {
        type: "error",
        protocolVersion: PROTOCOL_VERSION,
        error: "Request must be a JSON object."
      });
      return;
    }

    if (!state.authenticated) {
      this.authenticate(state, parsed);
      return;
    }

    const request = parsed as unknown as ClientEnvelope;
    if ((typeof request.id !== "string" && typeof request.id !== "number") ||
        (typeof request.id === "string" && request.id.length === 0) ||
        (typeof request.id === "number" && !Number.isSafeInteger(request.id)) ||
        typeof request.type !== "string" || request.type.length === 0) {
      this.writeClient(state, {
        type: "error",
        protocolVersion: PROTOCOL_VERSION,
        error: "Every request requires an id and type."
      });
      return;
    }

    try {
      await this.routeClientRequest(state, request);
    } catch (error) {
      this.writeClient(state, {
        type: "error",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        error: error instanceof Error ? error.message : String(error)
      });
    }
  }

  private authenticate(state: ClientState, request: Record<string, unknown>): void {
    if (request.type !== "auth" || typeof request.token !== "string") {
      this.writeClient(state, {
        type: "error",
        protocolVersion: PROTOCOL_VERSION,
        error: "Authentication required."
      });
      state.socket.destroy();
      return;
    }

    const supplied = Buffer.from(request.token, "utf8");
    const expected = Buffer.from(this.token, "utf8");
    const valid = supplied.length === expected.length && timingSafeEqual(supplied, expected);

    if (!valid) {
      this.writeClient(state, {
        type: "error",
        protocolVersion: PROTOCOL_VERSION,
        error: "Authentication failed."
      });
      state.socket.destroy();
      return;
    }

    const requestedClientId = request.client_id === undefined
      ? state.clientId
      : request.client_id;
    if (typeof requestedClientId !== "string" ||
        !/^[a-zA-Z0-9._:-]{1,128}$/.test(requestedClientId)) {
      this.writeClient(state, {
        type: "error",
        protocolVersion: PROTOCOL_VERSION,
        error: "client_id must contain 1-128 letters, numbers, dots, underscores, colons or hyphens."
      });
      state.socket.destroy();
      return;
    }

    // A reconnect using the same stable client identity replaces its stale pipe.
    for (const existing of this.clients.values()) {
      if (existing !== state && existing.authenticated &&
          existing.clientId === requestedClientId) {
        existing.socket.destroy();
      }
    }

    state.clientId = requestedClientId;
    state.authenticated = true;
    state.socket.setTimeout(0);
    this.writeClient(state, {
      type: "authenticated",
      protocolVersion: PROTOCOL_VERSION,
      clientId: state.clientId
    });
  }

  private async routeClientRequest(
    state: ClientState,
    request: ClientEnvelope
  ): Promise<void> {
    const payload = request.payload ?? {};
    if (!isRecord(payload)) throw new Error("payload must be a JSON object.");

    if (request.type === "broker.shutdown") {
      await this.audit.record({
        clientId: state.clientId,
        action: "broker.shutdown",
        outcome: "requested"
      });
      const response = {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        shuttingDown: true
      };
      if (!state.socket.destroyed && state.socket.writable) {
        state.socket.write(JSON.stringify(response) + "\\n", () => {
          void this.stop().then(() => process.exit(0)).catch(error => {
            process.stderr.write(
              `[windows-mcp-broker:shutdown-error] ${error instanceof Error ? error.stack : String(error)}\\n`
            );
            process.exit(1);
          });
        });
      }
      return;
    }

    if (request.type === "broker.status") {
      this.writeClient(state, {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        status: {
          workerRunning: this.worker.isRunning,
          connectedClients: [...this.clients.values()].filter(client => client.authenticated).length,
          activeJobs: this.jobs.activeCount(),
          pendingEvents: this.events.pendingCount(state.clientId),
          pipeName: this.pipeName
        }
      });
      return;
    }

    if (request.type === "broker.capabilities") {
      this.writeClient(state, {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        capabilities: [
          "session.create", "session.list", "session.close",
          "command.execute", "command.cancel",
          "job.status", "job.wait", "job.output.read",
          "broker.status", "broker.capabilities", "broker.shutdown",
          "event.publish", "event.read", "event.wait", "event.ack"
        ]
      });
      return;
    }

    if (request.type === "event.publish") {
      const source = getRequiredString(payload, "source", 128);
      const eventType = getRequiredString(payload, "event_type", 128);
      const severityValue = payload.severity ?? "info";
      const allowedSeverities = ["debug", "info", "success", "warning", "error"];
      if (typeof severityValue !== "string" ||
          !allowedSeverities.includes(severityValue)) {
        throw new Error("severity must be debug, info, success, warning or error.");
      }
      const eventPayload = payload.event_payload ?? {};
      if (!isRecord(eventPayload)) throw new Error("event_payload must be a JSON object.");
      const event = await this.events.publish({
        source,
        type: eventType,
        severity: severityValue as EventSeverity,
        payload: eventPayload
      });
      void this.audit.record({
        clientId: state.clientId,
        action: "event.publish",
        outcome: "succeeded"
      }).catch(auditError => {
        process.stderr.write(`[audit:error] ${auditError instanceof Error ? auditError.message : String(auditError)}\\n`);
      });
      this.writeClient(state, {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        event
      });
      return;
    }

    if (request.type === "event.read" || request.type === "event.wait") {
      const afterSequence = payload.after_sequence ?? 0;
      const limit = payload.limit ?? 100;
      const timeoutMs = payload.timeout_ms ?? 30_000;
      if (typeof afterSequence !== "number" || !Number.isInteger(afterSequence) || afterSequence < 0) {
        throw new Error("after_sequence must be a non-negative integer.");
      }
      if (typeof limit !== "number" || !Number.isInteger(limit) || limit < 1 || limit > 500) {
        throw new Error("limit must be an integer between 1 and 500.");
      }
      if (typeof timeoutMs !== "number" || !Number.isInteger(timeoutMs) ||
          timeoutMs < 0 || timeoutMs > 60_000) {
        throw new Error("timeout_ms must be an integer between 0 and 60000.");
      }

      const result = request.type === "event.wait"
        ? await this.events.wait(afterSequence, limit, state.clientId, timeoutMs)
        : this.events.read(afterSequence, limit, state.clientId);
      this.writeClient(state, {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        ...result
      });
      return;
    }

    if (request.type === "event.ack") {
      const eventId = getRequiredString(payload, "event_id", 128);
      const acknowledged = await this.events.acknowledge(eventId, state.clientId);
      void this.audit.record({
        clientId: state.clientId,
        action: "event.ack",
        outcome: acknowledged ? "succeeded" : "not_found"
      }).catch(auditError => {
        process.stderr.write(`[audit:error] ${auditError instanceof Error ? auditError.message : String(auditError)}\\n`);
      });
      this.writeClient(state, {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        eventId,
        acknowledged
      });
      return;
    }

    if (request.type === "job.status" || request.type === "job.wait") {
      const jobId = getRequiredString(payload, "job_id", 128);
      const job = this.jobs.get(jobId);
      if (!job) throw new Error("Job not found or expired.");
      if (job.ownerClientId !== state.clientId) {
        throw new Error("This client does not own the requested job.");
      }

      let snapshot = job;
      if (request.type === "job.wait") {
        const timeoutMs = payload.timeout_ms ?? 30_000;
        if (typeof timeoutMs !== "number" || !Number.isInteger(timeoutMs) ||
            timeoutMs < 0 || timeoutMs > 60_000) {
          throw new Error("timeout_ms must be an integer between 0 and 60000.");
        }
        snapshot = await this.jobs.wait(jobId, timeoutMs);
      }

      const { output: _output, ownerClientId: _owner, ...summary } = snapshot;
      this.writeClient(state, {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        job: summary
      });
      return;
    }

    if (request.type === "job.output.read") {
      const jobId = getRequiredString(payload, "job_id", 128);
      const job = this.jobs.get(jobId);
      if (!job) throw new Error("Job not found or expired.");
      if (job.ownerClientId !== state.clientId) {
        throw new Error("This client does not own the requested job.");
      }
      const afterSequence = payload.after_sequence ?? 0;
      const limit = payload.limit ?? 100;
      if (typeof afterSequence !== "number" || !Number.isInteger(afterSequence) || afterSequence < 0) {
        throw new Error("after_sequence must be a non-negative integer.");
      }
      if (typeof limit !== "number" || !Number.isInteger(limit) || limit < 1 || limit > 500) {
        throw new Error("limit must be an integer between 1 and 500.");
      }
      this.writeClient(state, {
        type: "response",
        id: request.id,
        protocolVersion: PROTOCOL_VERSION,
        jobId,
        ...this.jobs.readOutput(jobId, afterSequence, limit)
      });
      return;
    }

    const requestId = `${state.clientId}:${randomUUID()}`;
    const workerPayload: Record<string, unknown> = { ...payload };

    switch (request.type) {
      case "session.create":
        workerPayload.name = getRequiredString(payload, "name", 128);
        if (payload.cwd !== undefined) {
          workerPayload.cwd = getRequiredString(payload, "cwd", 32_768);
        }
        break;

      case "session.list":
        break;

      case "session.close":
        workerPayload.session_id = getRequiredString(payload, "session_id", 128);
        break;

      case "command.execute": {
        const sessionId = getRequiredString(payload, "session_id", 128);
        workerPayload.session_id = sessionId;
        workerPayload.script = getRequiredString(payload, "script", 1_000_000);
        workerPayload.timeout_ms = getTimeoutMs(payload);
        const job = this.jobs.create(state.clientId, sessionId);
        workerPayload.job_id = job.jobId;
        break;
      }

      case "command.cancel": {
        const jobId = getRequiredString(payload, "job_id", 128);
        const job = this.jobs.get(jobId);
        if (!job) throw new Error("Job not found or expired.");
        if (job.ownerClientId !== state.clientId) {
          throw new Error("This client does not own the requested job.");
        }
        if (["completed", "failed", "cancelled", "timed_out", "worker_lost"].includes(job.status)) {
          throw new Error(`Job is already terminal: ${job.status}.`);
        }
        workerPayload.job_id = jobId;
        break;
      }

      default:
        throw new Error(`Unsupported broker request type: ${request.type}`);
    }

    const auditEntry: {
      clientId: string;
      action: string;
      outcome: string;
      sessionId?: string;
      jobId?: string;
      scriptSha256?: string;
      scriptBytes?: number;
    } = {
      clientId: state.clientId,
      action: request.type,
      outcome: "submitted",
      ...(typeof workerPayload.session_id === "string"
        ? { sessionId: workerPayload.session_id }
        : {}),
      ...(typeof workerPayload.job_id === "string"
        ? { jobId: workerPayload.job_id }
        : {})
    };

    if (request.type === "command.execute" && typeof workerPayload.script === "string") {
      auditEntry.scriptSha256 = createHash("sha256")
        .update(workerPayload.script, "utf8")
        .digest("hex");
      auditEntry.scriptBytes = Buffer.byteLength(workerPayload.script, "utf8");
    }

    // Fail closed: a command is not sent to PowerShell if its audit record
    // cannot be durably appended. Release the reserved job if audit fails.
    try {
      await this.audit.record(auditEntry);
    } catch (error) {
      if (request.type === "command.execute" && typeof workerPayload.job_id === "string") {
        this.jobs.fail(workerPayload.job_id, "Audit log write failed; command was not executed.");
      }
      throw error;
    }

    this.pending.set(requestId, {
      clientId: state.clientId,
      clientRequestId: request.id,
      socket: state.socket,
      action: request.type,
      ...(request.type === "command.execute" && typeof workerPayload.job_id === "string"
        ? { jobId: workerPayload.job_id }
        : {})
    });

    try {
      await this.worker.send({
        version: PROTOCOL_VERSION,
        id: requestId,
        type: this.toWorkerType(request.type),
        payload: workerPayload
      });
    } catch (error) {
      this.pending.delete(requestId);
      if (request.type === "command.execute" && typeof workerPayload.job_id === "string") {
        this.jobs.fail(workerPayload.job_id, "Worker request could not be sent.");
      }
      void this.audit.record({
        clientId: state.clientId,
        action: request.type,
        outcome: "send_failed",
        ...(typeof workerPayload.session_id === "string"
          ? { sessionId: workerPayload.session_id }
          : {}),
        ...(typeof workerPayload.job_id === "string"
          ? { jobId: workerPayload.job_id }
          : {})
      }).catch(auditError => {
        process.stderr.write(`[audit:error] ${auditError instanceof Error ? auditError.message : String(auditError)}\\n`);
      });
      throw error;
    }
  }

  private toWorkerType(type: string): string {
    switch (type) {
      case "session.create": return "session.create";
      case "session.list": return "session.list";
      case "session.close": return "session.close";
      case "command.execute": return "command.execute";
      case "command.cancel": return "command.cancel";
      default: throw new Error("Unsupported worker operation.");
    }
  }

  private routeWorkerMessage(message: WorkerEnvelope): void {
    if (typeof message.requestId !== "string") return;
    const pending = this.pending.get(message.requestId);
    if (!pending) return;

    const pendingJobId = pending.jobId;
    if (message.type === "event.publish" && pendingJobId) {
      const eventMessage = message as unknown as Record<string, unknown>;
      const source = eventMessage.source;
      const eventType = eventMessage.eventType;
      const severity = eventMessage.severity;
      const eventPayload = eventMessage.eventPayload;
      const allowedSeverities = ["debug", "info", "success", "warning", "error"];

      if (typeof source !== "string" || source.length < 1 || source.length > 128 ||
          typeof eventType !== "string" || eventType.length < 1 || eventType.length > 128 ||
          typeof severity !== "string" || !allowedSeverities.includes(severity) ||
          !isRecord(eventPayload)) {
        process.stderr.write("[broker:event] Ignored invalid Send-McpEvent payload.\\n");
        return;
      }

      void this.events.publish({
        source,
        type: eventType,
        severity: severity as EventSeverity,
        payload: eventPayload
      }).then(() => this.audit.record({
        clientId: pending.clientId,
        action: "powershell.event.publish",
        outcome: "succeeded",
        jobId: pendingJobId
      })).catch(error => {
        process.stderr.write(
          `[broker:event:error] ${error instanceof Error ? error.message : String(error)}\\n`
        );
        void this.audit.record({
          clientId: pending.clientId,
          action: "powershell.event.publish",
          outcome: "failed",
          jobId: pendingJobId
        }).catch(auditError => {
          process.stderr.write(
            `[audit:error] ${auditError instanceof Error ? auditError.message : String(auditError)}\\n`
          );
        });
      });
      return;
    }

    if (message.type === "job.accepted" && pending.jobId) {
      this.jobs.markRunning(pending.jobId);
    } else if (message.type === "job.output" && pending.jobId &&
               typeof message.sequence === "number" &&
               typeof message.stream === "string" &&
               typeof message.text === "string") {
      this.jobs.appendOutput(pending.jobId, {
        sequence: message.sequence,
        stream: message.stream,
        text: message.text
      });
    } else if (message.type === "job.completed" && pending.jobId && isRecord(message.result)) {
      this.jobs.complete(pending.jobId, message.result);
    } else if ((message.type === "job.failed" || message.type === "error") && pending.jobId) {
      this.jobs.fail(
        pending.jobId,
        typeof message.error === "string" ? message.error : "Worker job failed."
      );
    }

    this.writeClientSocket(pending.socket, {
      ...message,
      id: pending.clientRequestId,
      protocolVersion: PROTOCOL_VERSION
    });

    const terminal = message.type === "response" ||
      message.type === "error" ||
      message.type === "job.completed" ||
      message.type === "job.failed";

    if (terminal) {
      this.pending.delete(message.requestId);
      const result = isRecord(message.result) ? message.result : undefined;
      const failed = message.type === "error" || message.type === "job.failed" ||
        (message.type === "response" && message.success === false) ||
        (message.type === "job.completed" && result?.success !== true);
      void this.audit.record({
        clientId: pending.clientId,
        action: pending.action,
        outcome: failed ? "failed" : "succeeded",
        ...(pending.jobId ? { jobId: pending.jobId } : {})
      }).catch(auditError => {
        process.stderr.write(`[audit:error] ${auditError instanceof Error ? auditError.message : String(auditError)}\\n`);
      });
    }
  }

  private failPending(reason: string): void {
    for (const [requestId, pending] of this.pending) {
      this.writeClientSocket(pending.socket, {
        type: "error",
        id: pending.clientRequestId,
        protocolVersion: PROTOCOL_VERSION,
        error: reason
      });
      this.pending.delete(requestId);
      if (pending.jobId) this.jobs.fail(pending.jobId, reason, "worker_lost");
      void this.audit.record({
        clientId: pending.clientId,
        action: pending.action,
        outcome: "worker_lost",
        ...(pending.jobId ? { jobId: pending.jobId } : {})
      }).catch(auditError => {
        process.stderr.write(`[audit:error] ${auditError instanceof Error ? auditError.message : String(auditError)}\\n`);
      });
    }
  }

  private writeClient(state: ClientState, message: Record<string, unknown>): void {
    this.writeClientSocket(state.socket, message);
  }

  private writeClientSocket(socket: Socket, message: Record<string, unknown>): void {
    if (socket.destroyed || !socket.writable) return;
    if (socket.writableLength > 4 * 1024 * 1024) {
      socket.destroy(new Error("Client output backlog exceeded the 4 MB safety limit."));
      return;
    }
    socket.write(JSON.stringify(message) + "\n");
  }
}

const broker = new WindowsMcpBroker();

const shutdown = async (signal: string): Promise<void> => {
  process.stderr.write(`[windows-mcp-broker] received ${signal}; shutting down\n`);
  await broker.stop();
  process.exit(0);
};

process.once("SIGINT", () => void shutdown("SIGINT"));
process.once("SIGTERM", () => void shutdown("SIGTERM"));

broker.start().catch(async error => {
  process.stderr.write(
    `[windows-mcp-broker:fatal] ${error instanceof Error ? error.stack : String(error)}\n`
  );
  await broker.stop();
  process.exitCode = 1;
});
