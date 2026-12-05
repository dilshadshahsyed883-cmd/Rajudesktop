import { appendFile, mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { homedir } from "node:os";
import { randomUUID } from "node:crypto";

export type EventSeverity = "debug" | "info" | "success" | "warning" | "error";

export interface BrokerEvent {
  eventId: string;
  sequence: number;
  timestamp: string;
  source: string;
  type: string;
  severity: EventSeverity;
  payload: Record<string, unknown>;
  acknowledgedBy: string[];
}

export interface PublishEventInput {
  source: string;
  type: string;
  severity: EventSeverity;
  payload: Record<string, unknown>;
}

export interface EventReadResult {
  events: BrokerEvent[];
  nextSequence: number;
  hasMore: boolean;
}

type PersistedRecord =
  | { recordType: "event"; event: BrokerEvent }
  | { recordType: "ack"; eventId: string; clientId: string; timestamp: string };

const MAX_EVENTS = 10_000;
const MAX_RECORDS_BEFORE_COMPACTION = 5_000;
const MAX_EVENT_PAYLOAD_BYTES = 64 * 1024;
const RETENTION_MS = 30 * 24 * 60 * 60 * 1000;

export class EventStore {
  private readonly events = new Map<string, BrokerEvent>();
  private sequence = 0;
  private recordCount = 0;
  private queue: Promise<unknown> = Promise.resolve();
  private readonly filePath = resolve(
    process.env.PS_MCP_EVENT_LOG_PATH ??
    join(process.env.LOCALAPPDATA ?? homedir(), "WindowsPowerShellMcp", "events.jsonl")
  );
  private readonly waiters = new Set<() => void>();

  async initialize(): Promise<void> {
    await mkdir(dirname(this.filePath), { recursive: true });
    let content = "";
    try {
      content = await readFile(this.filePath, "utf8");
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }

    for (const line of content.split(/\r?\n/)) {
      if (!line.trim()) continue;
      try {
        const record = JSON.parse(line) as PersistedRecord;
        if (record.recordType === "event" && record.event?.eventId) {
          const event = {
            ...record.event,
            acknowledgedBy: Array.isArray(record.event.acknowledgedBy)
              ? [...record.event.acknowledgedBy]
              : []
          };
          this.events.set(event.eventId, event);
          this.sequence = Math.max(this.sequence, event.sequence);
          this.recordCount += 1;
        } else if (record.recordType === "ack") {
          const event = this.events.get(record.eventId);
          if (event && !event.acknowledgedBy.includes(record.clientId)) {
            event.acknowledgedBy.push(record.clientId);
          }
          this.recordCount += 1;
        }
      } catch {
        // Ignore a torn or malformed final JSONL record; valid records remain usable.
      }
    }

    // Apply the 30-day retention policy on every startup, not only when the
    // record-count threshold happens to trigger compaction.
    await this.serialize(async () => {
      await this.compactUnsafe();
    });
  }

  async publish(input: PublishEventInput): Promise<BrokerEvent> {
    if (Buffer.byteLength(JSON.stringify(input.payload), "utf8") > MAX_EVENT_PAYLOAD_BYTES) {
      throw new Error("Event payload exceeds the 64 KB limit.");
    }

    return this.serialize(async () => {
      const event: BrokerEvent = {
        eventId: `evt_${randomUUID().replaceAll("-", "")}`,
        sequence: ++this.sequence,
        timestamp: new Date().toISOString(),
        source: input.source,
        type: input.type,
        severity: input.severity,
        payload: input.payload,
        acknowledgedBy: []
      };

      await appendFile(
        this.filePath,
        JSON.stringify({ recordType: "event", event } satisfies PersistedRecord) + "\n",
        "utf8"
      );
      this.events.set(event.eventId, event);
      this.recordCount += 1;

      if (this.shouldCompact()) await this.compactUnsafe();
      this.notifyWaiters();
      return this.snapshot(event);
    });
  }

  read(afterSequence: number, limit: number, clientId: string): EventReadResult {
    const cutoff = Date.now() - RETENTION_MS;
    const candidates = [...this.events.values()]
      .filter(event => event.sequence > afterSequence && Date.parse(event.timestamp) >= cutoff)
      .sort((a, b) => a.sequence - b.sequence);

    const events: BrokerEvent[] = [];
    let scannedSequence = afterSequence;

    for (const event of candidates) {
      scannedSequence = event.sequence;
      if (!event.acknowledgedBy.includes(clientId)) {
        events.push(this.snapshot(event));
      }
      if (events.length >= limit) break;
    }

    return {
      events,
      nextSequence: scannedSequence,
      hasMore: candidates.some(event => event.sequence > scannedSequence)
    };
  }

  async wait(
    afterSequence: number,
    limit: number,
    clientId: string,
    timeoutMs: number
  ): Promise<EventReadResult> {
    const current = this.read(afterSequence, limit, clientId);
    if (current.events.length > 0 || timeoutMs <= 0) return current;

    await new Promise<void>(resolveWait => {
      let settled = false;
      const finish = (): void => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        this.waiters.delete(finish);
        resolveWait();
      };
      const timer = setTimeout(finish, timeoutMs);
      this.waiters.add(finish);
      // Re-read after subscribing to avoid missing an event published in
      // the gap between the first read and waiter registration.
      if (this.read(afterSequence, limit, clientId).events.length > 0) finish();
    });

    return this.read(afterSequence, limit, clientId);
  }

  async acknowledge(eventId: string, clientId: string): Promise<boolean> {
    return this.serialize(async () => {
      const event = this.events.get(eventId);
      if (!event) return false;
      if (event.acknowledgedBy.includes(clientId)) return true;

      const record: PersistedRecord = {
        recordType: "ack",
        eventId,
        clientId,
        timestamp: new Date().toISOString()
      };
      await appendFile(this.filePath, JSON.stringify(record) + "\n", "utf8");
      event.acknowledgedBy.push(clientId);
      this.recordCount += 1;

      if (this.shouldCompact()) await this.compactUnsafe();
      this.notifyWaiters();
      return true;
    });
  }

  pendingCount(clientId: string): number {
    const cutoff = Date.now() - RETENTION_MS;
    let count = 0;
    for (const event of this.events.values()) {
      if (Date.parse(event.timestamp) >= cutoff &&
          !event.acknowledgedBy.includes(clientId)) count += 1;
    }
    return count;
  }

  async flush(): Promise<void> {
    await this.queue;
  }

  private serialize<T>(operation: () => Promise<T>): Promise<T> {
    const result = this.queue.then(operation, operation);
    this.queue = result.then(() => undefined, () => undefined);
    return result;
  }

  private shouldCompact(): boolean {
    return this.events.size > MAX_EVENTS ||
      this.recordCount > MAX_RECORDS_BEFORE_COMPACTION;
  }

  private async compactUnsafe(): Promise<void> {
    const cutoff = Date.now() - RETENTION_MS;
    const retained = [...this.events.values()]
      .filter(event => Date.parse(event.timestamp) >= cutoff)
      .sort((a, b) => a.sequence - b.sequence)
      .slice(-MAX_EVENTS);

    const temporaryPath = `${this.filePath}.tmp`;
    const lines = retained.map(event =>
      JSON.stringify({ recordType: "event", event } satisfies PersistedRecord)
    );
    await writeFile(temporaryPath, lines.length > 0 ? lines.join("\n") + "\n" : "", "utf8");
    await rename(temporaryPath, this.filePath);

    this.events.clear();
    for (const event of retained) this.events.set(event.eventId, event);
    this.recordCount = retained.length;
  }

  private notifyWaiters(): void {
    for (const waiter of [...this.waiters]) waiter();
  }

  private snapshot(event: BrokerEvent): BrokerEvent {
    return {
      ...event,
      payload: { ...event.payload },
      acknowledgedBy: [...event.acknowledgedBy]
    };
  }
}
