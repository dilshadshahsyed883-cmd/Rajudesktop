import { McpServer } from "@modelcontextprotocol/server";
import { serveStdio } from "@modelcontextprotocol/server/stdio";
import {
  BrokerPipeClient
} from "@windows-powershell-mcp/protocol";
import { registerPowerShellTools } from "@windows-powershell-mcp/mcp-tools";

const token = process.env.PS_MCP_BROKER_TOKEN ?? "";
const broker = new BrokerPipeClient({
  token,
  clientId: "chatgpt-desktop",
  ...(process.env.PS_MCP_PIPE_NAME ? { pipeName: process.env.PS_MCP_PIPE_NAME } : {}),
  requestTimeoutMs: 30_000
});

async function main(): Promise<void> {
  await broker.connect();

  const handle = serveStdio(() => {
    const server = new McpServer({
      name: "windows-powershell-mcp",
      version: "0.1.0"
    });
    registerPowerShellTools(server, broker);
    return server;
  });

  const close = async (): Promise<void> => {
    try {
      await handle.close();
    } finally {
      broker.close();
    }
  };

  process.stdin.once("end", () => broker.close());
  process.stdin.once("close", () => broker.close());
  process.once("SIGINT", () => void close());
  process.once("SIGTERM", () => void close());

  process.stderr.write(
    "[windows-powershell-mcp:stdio] serving modern and legacy MCP clients through the shared broker\n"
  );
}

main().catch(error => {
  process.stderr.write(
    `[windows-powershell-mcp:stdio:fatal] ${error instanceof Error ? error.stack : String(error)}\n`
  );
  broker.close();
  process.exitCode = 1;
});
