import { randomUUID } from "node:crypto";
import { createConnection, type Socket } from "node:net";
import { createInterface, type Interface as ReadlineInterface } from "node:readline";

export interface BrokerMessage {
  type: string;
  id?: string | number;
  [key: string]: unknown;
}

interface PendingCall {
  resolve: (messages: BrokerMessage[]) => void;
  reject: (error: Error) => void;
  messages: BrokerMessage[];
  resolveOnJobAccepted: boolean;
  timer?: NodeJS.Timeout;
}

export interface BrokerPipeClientOptions {
  token: string;
  clientId?: string;
  pipeName?: string;
  requestTimeoutMs?: number;
}

const DEFAULT_PIPE_NAME = "\\\\.\\pipe\\windows-powershell-mcp-v1";
const TERMINAL_TYPES = new Set(["response", "error", "job.completed", "job.failed"]);

export class BrokerPipeClient {
  private socket: Socket | undefined;
  private lines: ReadlineInterface | undefined;
  private readonly pending = new Map<string, PendingCall>();
  private connected = false;
  private connecting: Promise<void> | undefined;
  private requestCounter = 0;
  private readonly clientId: string;

  constructor(private readonly options: BrokerPipeClientOptions) {
    this.clientId = options.clientId ?? process.env.PS_MCP_CLIENT_ID ?? randomUUID();
    if (!/^[a-zA-Z0-9._:-]{1,128}$/.test(this.clientId)) {
      throw new Error("Broker client ID must contain 1-128 letters, numbers, dots, underscores, colons or hyphens.");
    }
    if (Buffer.byteLength(options.token, "utf8") < 32) {
      throw new Error("Broker token must contain at least 32 UTF-8 bytes.");
    }
  }

  async connect(): Promise<void> {
    if (this.connected) return;
    if (this.connecting) return this.connecting;

    this.connecting = this.connectCore();
    try {
      await this.connecting;
    } finally {
      this.connecting = undefined;
    }
  }

  async request(
    type: string,
    payload: Record<string, unknown> = {},
    options: { timeoutMs?: number; resolveOnJobAccepted?: boolean } = {}
  ): Promise<BrokerMessage[]> {
    await this.connect();

    const socket = this.socket;
    if (!socket || socket.destroyed || !this.connected) {
      throw new Error("Broker pipe is not connected.");
    }

    const id = `mcp_${++this.requestCounter}_${randomUUID()}`;
    const timeoutMs = options.timeoutMs ?? this.options.requestTimeoutMs ?? 30_000;

    return await new Promise<BrokerMessage[]>((resolveCall, rejectCall) => {
      const pending: PendingCall = {
        resolve: resolveCall,
        reject: rejectCall,
        messages: [],
        resolveOnJobAccepted: options.resolveOnJobAccepted ?? false
      };

      if (timeoutMs > 0) {
        pending.timer = setTimeout(() => {
          this.pending.delete(id);
          rejectCall(new Error(`Broker request '${type}' timed out after ${timeoutMs} ms.`));
        }, timeoutMs);
      }

      this.pending.set(id, pending);
      const line = JSON.stringify({ id, type, payload }) + "\n";
      socket.write(line, "utf8", error => {
        if (error) {
          this.finishPending(id, error);
        }
      });
    });
  }

  close(): void {
    this.connected = false;
    this.lines?.close();
    this.lines = undefined;
    this.socket?.destroy();
    this.socket = undefined;
    this.rejectAll(new Error("Broker pipe client closed."));
  }

  private async connectCore(): Promise<void> {
    const socket = createConnection({
      path: this.options.pipeName ?? process.env.PS_MCP_PIPE_NAME ?? DEFAULT_PIPE_NAME
    });
    this.socket = socket;

    const lines = createInterface({ input: socket });
    this.lines = lines;

    await new Promise<void>((resolveConnect, rejectConnect) => {
      let authenticated = false;
      let settled = false;
      const timer = setTimeout(() => {
        fail(new Error("Timed out authenticating with the Windows MCP broker."));
      }, 5_000);

      const clearAuthTimer = (): void => clearTimeout(timer);
      const fail = (error: Error): void => {
        if (settled) return;
        settled = true;
        clearAuthTimer();
        socket.off("error", onSocketError);
        socket.off("close", onSocketClose);
        socket.destroy();
        rejectConnect(error);
      };
      const onSocketError = (error: Error): void => {
        if (!authenticated) fail(error);
        else {
          this.connected = false;
          this.rejectAll(error);
        }
      };
      const onSocketClose = (): void => {
        this.connected = false;
        if (!authenticated) fail(new Error("Broker closed the pipe during authentication."));
        else this.rejectAll(new Error("Broker pipe disconnected."));
      };

      socket.on("error", onSocketError);
      socket.on("close", onSocketClose);

      lines.on("line", line => {
        let message: BrokerMessage;
        try {
          message = JSON.parse(line) as BrokerMessage;
        } catch {
          const error = new Error("Broker returned an invalid JSON line.");
          if (!authenticated) fail(error);
          else {
            this.connected = false;
            this.rejectAll(error);
            socket.destroy();
          }
          return;
        }

        if (!authenticated) {
          if (message.type !== "authenticated") {
            fail(new Error(
              typeof message.error === "string" ? message.error : "Broker authentication failed."
            ));
            return;
          }

          authenticated = true;
          settled = true;
          this.connected = true;
          clearAuthTimer();
          resolveConnect();
          return;
        }

        this.dispatch(message);
      });

      socket.once("connect", () => {
        socket.write(JSON.stringify({
          type: "auth",
          token: this.options.token,
          client_id: this.clientId
        }) + "\n");
      });
    });
  }

  private dispatch(message: BrokerMessage): void {
    if (message.id === undefined) return;
    const id = String(message.id);
    const pending = this.pending.get(id);
    if (!pending) return;

    pending.messages.push(message);
    const accepted = pending.resolveOnJobAccepted && message.type === "job.accepted";
    if (accepted || TERMINAL_TYPES.has(message.type)) {
      this.finishPending(id);
    }
  }

  private finishPending(id: string, error?: Error): void {
    const pending = this.pending.get(id);
    if (!pending) return;
    this.pending.delete(id);
    if (pending.timer) clearTimeout(pending.timer);

    if (error) pending.reject(error);
    else pending.resolve(pending.messages);
  }

  private rejectAll(error: Error): void {
    for (const id of this.pending.keys()) this.finishPending(id, error);
  }
}
