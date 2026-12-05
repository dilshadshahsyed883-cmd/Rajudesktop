import { EventEmitter } from "node:events";
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { createInterface } from "node:readline";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { MAX_WORKER_LINE_BYTES, type WorkerEnvelope } from "./protocol.js";

const moduleDirectory = dirname(fileURLToPath(import.meta.url));

export interface WorkerClientOptions {
  workerProject?: string;
  workerDll?: string;
  dotnetHost?: string;
  configuration?: string;
}

export class WorkerClient extends EventEmitter {
  private child: ChildProcessWithoutNullStreams | undefined;
  private started = false;
  private ready = false;

  get isRunning(): boolean {
    return this.started && this.ready && this.child !== undefined;
  }

  constructor(private readonly options: WorkerClientOptions = {}) {
    super();
  }

  async start(): Promise<void> {
    if (this.started) return;

    const workerDll = this.options.workerDll ?? process.env.PS_MCP_WORKER_DLL;
    const project = resolve(
      this.options.workerProject ??
      process.env.PS_MCP_WORKER_PROJECT ??
      resolve(moduleDirectory, "../../../workers/powershell-worker/PowerShellWorker.csproj")
    );
    const dotnetHost = this.options.dotnetHost ?? process.env.PS_MCP_DOTNET_HOST ?? "dotnet";
    const configuration = this.options.configuration ??
      process.env.PS_MCP_WORKER_CONFIGURATION ?? "Release";

    const args = workerDll
      ? [resolve(workerDll)]
      : ["run", "--project", project, "--configuration", configuration, "--verbosity", "quiet"];

    const cwd = dirname(project);
    const workerEnvironment: NodeJS.ProcessEnv = { ...process.env };
    // The PowerShell worker does not need MCP bearer credentials or adapter identity.
    delete workerEnvironment.PS_MCP_BROKER_TOKEN;
    delete workerEnvironment.PS_MCP_CLIENT_ID;

    const child = spawn(dotnetHost, args, {
      cwd,
      windowsHide: true,
      shell: false,
      stdio: ["pipe", "pipe", "pipe"],
      env: {
        ...workerEnvironment,
        DOTNET_NOLOGO: "1",
        DOTNET_CLI_TELEMETRY_OPTOUT: "1"
      }
    });

    this.child = child;

    const lines = createInterface({ input: child.stdout });
    lines.on("line", line => this.handleWorkerLine(line));

    child.stderr.on("data", chunk => {
      const message = String(chunk).trimEnd();
      if (message.length > 0) this.emit("diagnostic", message);
    });

    child.once("error", error => this.emit("workerError", error));
    child.once("exit", (code, signal) => {
      const wasStarted = this.started;
      this.started = false;
      this.ready = false;
      this.child = undefined;
      if (wasStarted) this.emit("exit", { code, signal });
    });

    await new Promise<void>((resolveSpawn, rejectSpawn) => {
      child.once("spawn", resolveSpawn);
      child.once("error", rejectSpawn);
    });

    if (child.exitCode !== null || child.signalCode !== null) {
      this.child = undefined;
      throw new Error(
        `PowerShell worker exited during startup (code=${child.exitCode}, signal=${child.signalCode}).`
      );
    }

    this.started = true;
    if (!this.ready) {
      await new Promise<void>((resolveReady, rejectReady) => {
        const onReady = (): void => {
          cleanup();
          resolveReady();
        };
        const onExit = (details: unknown): void => {
          cleanup();
          rejectReady(new Error(`PowerShell worker exited before readiness: ${JSON.stringify(details)}`));
        };
        const timer = setTimeout(() => {
          cleanup();
          child.kill();
          rejectReady(new Error("Timed out waiting for PowerShell worker readiness."));
        }, 30_000);
        const cleanup = (): void => {
          clearTimeout(timer);
          this.off("ready", onReady);
          this.off("exit", onExit);
        };
        this.once("ready", onReady);
        this.once("exit", onExit);
        if (this.ready) onReady();
      });
    }
  }

  async send(message: Record<string, unknown>): Promise<void> {
    const child = this.child;
    if (!child || !child.stdin.writable || !this.started) {
      throw new Error("PowerShell worker is not running.");
    }

    const line = JSON.stringify(message) + "\n";
    await new Promise<void>((resolveWrite, rejectWrite) => {
      child.stdin.write(line, "utf8", error => {
        if (error) rejectWrite(error);
        else resolveWrite();
      });
    });
  }

  async shutdown(): Promise<void> {
    const child = this.child;
    if (!child || !this.started) return;

    const exited = new Promise<void>(resolveExit => {
      if (child.exitCode !== null || child.signalCode !== null) {
        resolveExit();
        return;
      }
      child.once("exit", () => resolveExit());
    });

    try {
      await this.send({
        version: 1,
        id: "broker-shutdown",
        type: "worker.shutdown",
        payload: {}
      });
      await Promise.race([
        exited,
        new Promise<void>(resolveTimeout => setTimeout(resolveTimeout, 5_000))
      ]);
      if (child.exitCode === null && child.signalCode === null) child.kill();
    } catch {
      child.kill();
    }
  }

  private handleWorkerLine(line: string): void {
    if (Buffer.byteLength(line, "utf8") > MAX_WORKER_LINE_BYTES) {
      this.emit("workerError", new Error("Worker response exceeded the 4 MB line limit."));
      this.child?.kill();
      return;
    }

    try {
      const message = JSON.parse(line) as WorkerEnvelope;
      if (message.type === "worker.ready") {
        this.ready = true;
        this.emit("ready");
        return;
      }
      this.emit("message", message);
    } catch (error) {
      this.emit("workerError", new Error(
        `Worker emitted invalid JSON: ${error instanceof Error ? error.message : String(error)}`
      ));
    }
  }
}
