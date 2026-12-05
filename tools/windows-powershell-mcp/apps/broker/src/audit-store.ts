import { appendFile, mkdir, rename, rm, stat } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { homedir } from "node:os";
import { randomUUID } from "node:crypto";

export interface AuditEntryInput {
  clientId: string;
  action: string;
  outcome: string;
  sessionId?: string;
  jobId?: string;
  scriptSha256?: string;
  scriptBytes?: number;
  errorCode?: string;
}

export interface AuditEntry extends AuditEntryInput {
  auditId: string;
  timestamp: string;
}

const MAX_AUDIT_FILE_BYTES = 10 * 1024 * 1024;
const ROTATION_COUNT = 4;
const MAX_ENTRY_BYTES = 16 * 1024;

export class AuditStore {
  private queue: Promise<unknown> = Promise.resolve();
  private readonly filePath = resolve(
    process.env.PS_MCP_AUDIT_LOG_PATH ??
    join(process.env.LOCALAPPDATA ?? homedir(), "WindowsPowerShellMcp", "audit.jsonl")
  );

  async initialize(): Promise<void> {
    await mkdir(dirname(this.filePath), { recursive: true });
  }

  async record(input: AuditEntryInput): Promise<AuditEntry> {
    const entry: AuditEntry = {
      ...input,
      auditId: `audit_${randomUUID().replaceAll("-", "")}`,
      timestamp: new Date().toISOString()
    };
    const line = JSON.stringify(entry) + "\n";
    if (Buffer.byteLength(line, "utf8") > MAX_ENTRY_BYTES) {
      throw new Error("Audit entry exceeds the 16 KB limit.");
    }

    await this.serialize(async () => {
      await this.rotateIfNeeded();
      await appendFile(this.filePath, line, "utf8");
    });

    return entry;
  }

  async flush(): Promise<void> {
    await this.queue;
  }

  private async rotateIfNeeded(): Promise<void> {
    let size = 0;
    try {
      size = (await stat(this.filePath)).size;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
    if (size < MAX_AUDIT_FILE_BYTES) return;

    await rm(`${this.filePath}.${ROTATION_COUNT}`, { force: true });
    for (let index = ROTATION_COUNT - 1; index >= 1; index -= 1) {
      try {
        await rm(`${this.filePath}.${index + 1}`, { force: true });
        await rename(`${this.filePath}.${index}`, `${this.filePath}.${index + 1}`);
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      }
    }
    await rename(this.filePath, `${this.filePath}.1`);
  }

  private serialize<T>(operation: () => Promise<T>): Promise<T> {
    const result = this.queue.then(operation, operation);
    this.queue = result.then(() => undefined, () => undefined);
    return result;
  }
}
