import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { timingSafeEqual } from "node:crypto";
import { createMcpHandler, McpServer } from "@modelcontextprotocol/server";
import { toNodeHandler } from "@modelcontextprotocol/node";
import { BrokerPipeClient } from "@windows-powershell-mcp/protocol";
import { registerPowerShellTools } from "@windows-powershell-mcp/mcp-tools";

const token = process.env.PS_MCP_BROKER_TOKEN ?? "";
const port = Number(process.env.PS_MCP_HTTP_PORT ?? "39420");
const host = "127.0.0.1";

if (Buffer.byteLength(token, "utf8") < 32) {
  throw new Error("PS_MCP_BROKER_TOKEN must contain at least 32 UTF-8 bytes.");
}
if (!Number.isInteger(port) || port < 1024 || port > 65535) {
  throw new Error("PS_MCP_HTTP_PORT must be an integer between 1024 and 65535.");
}

const broker = new BrokerPipeClient({
  token,
  clientId: "custom-desktop-app",
  ...(process.env.PS_MCP_PIPE_NAME ? { pipeName: process.env.PS_MCP_PIPE_NAME } : {}),
  requestTimeoutMs: 30_000
});

const defaultOrigins = [
  `http://127.0.0.1:${port}`,
  `http://localhost:${port}`
];
const allowedOrigins = new Set([
  ...defaultOrigins,
  ...(process.env.PS_MCP_ALLOWED_ORIGINS ?? "")
    .split(",")
    .map(value => value.trim())
    .filter(Boolean)
]);
const allowedHosts = new Set([
  `127.0.0.1:${port}`,
  `localhost:${port}`
]);

function sendError(res: ServerResponse, status: number, message: string): void {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.end(JSON.stringify({ error: message }));
}

function isAuthorized(header: string | undefined): boolean {
  if (!header?.startsWith("Bearer ")) return false;
  const supplied = Buffer.from(header.slice("Bearer ".length), "utf8");
  const expected = Buffer.from(token, "utf8");
  return supplied.length === expected.length && timingSafeEqual(supplied, expected);
}

const allowedCorsHeaders = new Set([
  "authorization",
  "content-type",
  "mcp-protocol-version",
  "mcp-session-id",
  "last-event-id",
  "mcp-method",
  "mcp-name"
]);

function validateCorsHeaders(requested: string | undefined): string[] | undefined {
  if (!requested) return [];
  const headers = requested.split(",").map(value => value.trim().toLowerCase()).filter(Boolean);
  if (headers.some(name =>
    !allowedCorsHeaders.has(name) && !/^mcp-param-[a-z0-9_-]+$/.test(name)
  )) {
    return undefined;
  }
  return headers;
}

function applyCors(
  res: ServerResponse,
  origin: string | undefined,
  requestedHeaders: string[]
): void {
  if (!origin) return;
  res.setHeader("Access-Control-Allow-Origin", origin);
  res.setHeader("Vary", "Origin");
  res.setHeader("Access-Control-Allow-Headers", requestedHeaders.join(", "));
  res.setHeader(
    "Access-Control-Expose-Headers",
    "Mcp-Session-Id, Mcp-Protocol-Version"
  );
  res.setHeader("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS");
  res.setHeader("Access-Control-Max-Age", "600");
}

const handler = createMcpHandler(() => {
  const mcp = new McpServer({
    name: "windows-powershell-mcp",
    version: "0.1.0"
  });
  registerPowerShellTools(mcp, broker);
  return mcp;
}, { legacy: "stateless" });

const nodeHandler = toNodeHandler(handler);

const httpServer = createServer(async (req: IncomingMessage, res: ServerResponse) => {
  const requestHost = (req.headers.host ?? "").toLowerCase();
  if (!allowedHosts.has(requestHost)) {
    sendError(res, 403, "Host header is not allowed.");
    return;
  }

  const origin = req.headers.origin;
  if (origin && !allowedOrigins.has(origin)) {
    sendError(res, 403, "Origin is not allowed.");
    return;
  }

  const corsHeaders = validateCorsHeaders(req.headers["access-control-request-headers"]);
  if (corsHeaders === undefined) {
    sendError(res, 403, "Requested CORS headers are not allowed.");
    return;
  }
  applyCors(res, origin, corsHeaders);

  if (req.url?.split("?")[0] !== "/mcp") {
    sendError(res, 404, "Not found.");
    return;
  }

  if (req.method === "OPTIONS") {
    res.statusCode = 204;
    res.end();
    return;
  }

  if (!isAuthorized(req.headers.authorization)) {
    res.setHeader("WWW-Authenticate", "Bearer");
    sendError(res, 401, "Bearer authentication required.");
    return;
  }

  try {
    await nodeHandler(req, res);
  } catch (error) {
    process.stderr.write(
      `[windows-powershell-mcp:http] ${error instanceof Error ? error.stack : String(error)}\n`
    );
    if (!res.headersSent) sendError(res, 500, "MCP request failed.");
    else res.destroy();
  }
});

async function shutdown(signal: string): Promise<void> {
  process.stderr.write(`[windows-powershell-mcp:http] received ${signal}; shutting down\n`);
  const serverClosed = new Promise<void>(resolveClose => {
    httpServer.close(() => resolveClose());
  });
  await handler.close();
  await serverClosed;
  broker.close();
  process.exit(0);
}

process.once("SIGINT", () => void shutdown("SIGINT"));
process.once("SIGTERM", () => void shutdown("SIGTERM"));

async function main(): Promise<void> {
  await broker.connect();
  await new Promise<void>((resolveListen, rejectListen) => {
    httpServer.once("error", rejectListen);
    httpServer.listen(port, host, () => {
      httpServer.off("error", rejectListen);
      resolveListen();
    });
  });
  process.stderr.write(
    `[windows-powershell-mcp:http] listening at http://${host}:${port}/mcp\n`
  );
}

main().catch(error => {
  process.stderr.write(
    `[windows-powershell-mcp:http:fatal] ${error instanceof Error ? error.stack : String(error)}\n`
  );
  broker.close();
  process.exitCode = 1;
});
