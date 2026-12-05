import { createServer, type Server, type Socket } from "node:net";
import { randomUUID, timingSafeEqual } from "node:crypto";
import { StringDecoder } from "node:string_decoder";
import { WorkerClient } from "./worker-client.js";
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
  private readonly jobs = new Map<string, { clientId: string; requestId: string }>();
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

    await this.worker.start();
    this.worker.on("message", (message: WorkerEnvelope) => this.routeWorkerMessage(message));
    this.worker.on("diagnostic", (message: string) => {
      process.stderr.write(`[powershell-worker] ${message}\n`);
    });
    this.worker.on("workerError", (error: Error) => {
      process.stderr.write(`[powershell-worker:error] ${error.message}\n`);
    });
    this.worker.on("exit", details => {
      process.stderr.write(`[powershell-worker:exit] ${JSON.stringify(details)}\n`);
      this.failPending("PowerShell worker stopped. Active sessions have been lost.");
    });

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
  }

  private acceptClient(socket: Socket): void {
    if (this.clients.size >= MAX_CLIENTS) {
      socket.end(JSON.stringify({ type: "error", error: "Maximum client count reached." }) + "\n");
      return;
    }

    socket.setNoDelay(true);
    socket.setTimeout(5_000);
    const state: ClientState = {
      clientId: randomUUID(),
      socket,
      authenticated: false,
      decoder: new StringDecoder("utf8"),
      buffered: ""
    };

    this.clients.set(state.clientId, state);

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
      this.clients.delete(state.clientId);
    });
    socket.on("close", () => this.clients.delete(state.clientId));
    socket.on("error", error => {
      process.stderr.write(`[client:${state.clientId}] ${error.message}\n`);
      this.clients.delete(state.clientId);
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
        !Number.isFinite(Number(request.id)) && typeof request.id === "number" ||
        typeof request.type !== "string") {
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
        workerPayload.session_id = getRequiredString(payload, "session_id", 128);
        workerPayload.script = getRequiredString(payload, "script", 1_000_000);
        workerPayload.timeout_ms = getTimeoutMs(payload);
        const jobId = `job_${randomUUID().replaceAll("-", "")}`;
        workerPayload.job_id = jobId;
        this.jobs.set(jobId, { clientId: state.clientId, requestId });
        break;
      }

      case "command.cancel": {
        const jobId = getRequiredString(payload, "job_id", 128);
        const job = this.jobs.get(jobId);
        if (!job) throw new Error("Job not found or already completed.");
        if (job.clientId !== state.clientId) {
          throw new Error("Only the client that started this job can cancel it.");
        }
        workerPayload.job_id = jobId;
        break;
      }

      default:
        throw new Error(`Unsupported broker request type: ${request.type}`);
    }

    this.pending.set(requestId, {
      clientId: state.clientId,
      clientRequestId: request.id,
      socket: state.socket,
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
      if (typeof workerPayload.job_id === "string") {
        this.jobs.delete(workerPayload.job_id);
      }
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
      if (pending.jobId) this.jobs.delete(pending.jobId);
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
      if (pending.jobId) this.jobs.delete(pending.jobId);
    }
  }

  private writeClient(state: ClientState, message: Record<string, unknown>): void {
    this.writeClientSocket(state.socket, message);
  }

  private writeClientSocket(socket: Socket, message: Record<string, unknown>): void {
    if (socket.destroyed || !socket.writable) return;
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

broker.start().catch(error => {
  process.stderr.write(
    `[windows-mcp-broker:fatal] ${error instanceof Error ? error.stack : String(error)}\n`
  );
  process.exitCode = 1;
});
