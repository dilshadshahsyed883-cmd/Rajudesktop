import { randomUUID } from "node:crypto";

export type JobStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "timed_out"
  | "worker_lost";

export interface JobOutput {
  sequence: number;
  stream: string;
  text: string;
}

export interface JobSnapshot {
  jobId: string;
  ownerClientId: string;
  sessionId: string;
  status: JobStatus;
  createdAt: string;
  updatedAt: string;
  output: JobOutput[];
  outputTruncated: boolean;
  result?: Record<string, unknown>;
  error?: string;
}

interface JobEntry extends JobSnapshot {
  waiters: Set<() => void>;
}

const TERMINAL = new Set<JobStatus>([
  "completed", "failed", "cancelled", "timed_out", "worker_lost"
]);

const MAX_RETAINED_JOBS = 500;
const MAX_ACTIVE_JOBS = 64;
const MAX_OUTPUT_EVENTS = 2_000;
const MAX_OUTPUT_BYTES = 2 * 1024 * 1024;

export class JobStore {
  private readonly jobs = new Map<string, JobEntry>();

  create(ownerClientId: string, sessionId: string): JobSnapshot {
    if (this.activeCount() >= MAX_ACTIVE_JOBS) {
      throw new Error(`Broker active-job limit reached (${MAX_ACTIVE_JOBS}).`);
    }
    const now = new Date().toISOString();
    const entry: JobEntry = {
      jobId: `job_${randomUUID().replaceAll("-", "")}`,
      ownerClientId,
      sessionId,
      status: "queued",
      createdAt: now,
      updatedAt: now,
      output: [],
      outputTruncated: false,
      waiters: new Set()
    };
    this.jobs.set(entry.jobId, entry);
    this.prune();
    return this.snapshot(entry);
  }

  get(jobId: string): JobSnapshot | undefined {
    const entry = this.jobs.get(jobId);
    return entry ? this.snapshot(entry) : undefined;
  }

  assertOwner(jobId: string, clientId: string): JobEntry {
    const entry = this.jobs.get(jobId);
    if (!entry) throw new Error("Job not found or expired.");
    if (entry.ownerClientId !== clientId) {
      throw new Error("This client does not own the requested job.");
    }
    return entry;
  }

  markRunning(jobId: string): void {
    const entry = this.jobs.get(jobId);
    if (!entry || TERMINAL.has(entry.status)) return;
    entry.status = "running";
    this.touch(entry);
  }

  appendOutput(jobId: string, output: JobOutput): void {
    const entry = this.jobs.get(jobId);
    if (!entry || TERMINAL.has(entry.status)) return;

    entry.output.push(output);
    let bytes = entry.output.reduce(
      (total, item) => total + Buffer.byteLength(item.text, "utf8"),
      0
    );

    while (entry.output.length > MAX_OUTPUT_EVENTS || bytes > MAX_OUTPUT_BYTES) {
      const removed = entry.output.shift();
      if (!removed) break;
      bytes -= Buffer.byteLength(removed.text, "utf8");
      entry.outputTruncated = true;
    }

    this.touch(entry);
  }

  complete(jobId: string, result: Record<string, unknown>): void {
    const entry = this.jobs.get(jobId);
    if (!entry) return;

    entry.result = result;
    if (result.cancelled === true) entry.status = "cancelled";
    else if (result.timedOut === true) entry.status = "timed_out";
    else entry.status = result.success === true ? "completed" : "failed";
    this.touch(entry, true);
  }

  fail(jobId: string, error: string, status: JobStatus = "failed"): void {
    const entry = this.jobs.get(jobId);
    if (!entry) return;
    entry.error = error;
    entry.status = status;
    this.touch(entry, true);
  }

  readOutput(jobId: string, afterSequence: number, limit: number): {
    events: JobOutput[];
    outputTruncated: boolean;
    nextSequence: number;
  } {
    const entry = this.jobs.get(jobId);
    if (!entry) throw new Error("Job not found or expired.");
    const events = entry.output
      .filter(item => item.sequence > afterSequence)
      .slice(0, limit);
    return {
      events,
      outputTruncated: entry.outputTruncated,
      nextSequence: events.length > 0
        ? events[events.length - 1]!.sequence
        : afterSequence
    };
  }

  async wait(jobId: string, timeoutMs: number): Promise<JobSnapshot> {
    const entry = this.jobs.get(jobId);
    if (!entry) throw new Error("Job not found or expired.");
    if (TERMINAL.has(entry.status) || timeoutMs <= 0) return this.snapshot(entry);

    await new Promise<void>(resolveWait => {
      let settled = false;
      const finish = (): void => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        entry.waiters.delete(finish);
        resolveWait();
      };
      const timer = setTimeout(finish, timeoutMs);
      entry.waiters.add(finish);
      // Re-check after subscribing so completion cannot be lost between
      // the initial state check and waiter registration.
      if (TERMINAL.has(entry.status)) finish();
    });

    return this.snapshot(entry);
  }

  activeCount(): number {
    let count = 0;
    for (const entry of this.jobs.values()) {
      if (!TERMINAL.has(entry.status)) count += 1;
    }
    return count;
  }

  private touch(entry: JobEntry, notifyWaiters = false): void {
    entry.updatedAt = new Date().toISOString();
    if (notifyWaiters) {
      for (const waiter of [...entry.waiters]) waiter();
    }
  }

  private snapshot(entry: JobEntry): JobSnapshot {
    return {
      jobId: entry.jobId,
      ownerClientId: entry.ownerClientId,
      sessionId: entry.sessionId,
      status: entry.status,
      createdAt: entry.createdAt,
      updatedAt: entry.updatedAt,
      output: [...entry.output],
      outputTruncated: entry.outputTruncated,
      ...(entry.result ? { result: { ...entry.result } } : {}),
      ...(entry.error ? { error: entry.error } : {})
    };
  }

  private prune(): void {
    if (this.jobs.size <= MAX_RETAINED_JOBS) return;
    const terminal = [...this.jobs.values()]
      .filter(entry => TERMINAL.has(entry.status))
      .sort((a, b) => a.createdAt.localeCompare(b.createdAt));

    while (this.jobs.size > MAX_RETAINED_JOBS && terminal.length > 0) {
      const oldest = terminal.shift();
      if (oldest) this.jobs.delete(oldest.jobId);
    }
  }
}
