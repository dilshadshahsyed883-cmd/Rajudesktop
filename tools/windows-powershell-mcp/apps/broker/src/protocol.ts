export const PROTOCOL_VERSION = 1;
export const MAX_CLIENT_LINE_BYTES = 1_048_576;
export const MAX_WORKER_LINE_BYTES = 4_194_304;
export const MAX_CLIENTS = 16;
export const DEFAULT_PIPE_NAME = "\\\\.\\pipe\\windows-powershell-mcp-v1";

export interface ClientEnvelope {
  id: string | number;
  type: string;
  payload?: Record<string, unknown>;
}

export interface WorkerEnvelope {
  type: string;
  requestId?: string;
  jobId?: string;
  sessionId?: string;
  success?: boolean;
  error?: string;
  [key: string]: unknown;
}

export interface BrokerEnvelope {
  type: string;
  id?: string | number;
  protocolVersion: number;
  [key: string]: unknown;
}

export interface PendingRequest {
  clientId: string;
  clientRequestId: string | number;
  socket: import("node:net").Socket;
  action: string;
  jobId?: string;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function getRequiredString(
  value: Record<string, unknown>,
  field: string,
  maximumLength = 1_000_000
): string {
  const candidate = value[field];
  if (typeof candidate !== "string" || candidate.trim().length === 0) {
    throw new Error(`Field '${field}' is required.`);
  }
  if (candidate.length > maximumLength) {
    throw new Error(`Field '${field}' exceeds the maximum length of ${maximumLength}.`);
  }
  return candidate;
}

export function getTimeoutMs(value: Record<string, unknown>): number {
  const timeout = value.timeout_ms ?? 120_000;
  if (typeof timeout !== "number" || !Number.isInteger(timeout) ||
      timeout < 0 || timeout > 86_400_000) {
    throw new Error("timeout_ms must be an integer between 0 and 86400000.");
  }
  return timeout;
}
