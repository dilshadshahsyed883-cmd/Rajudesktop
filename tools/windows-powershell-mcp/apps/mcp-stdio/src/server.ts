import { McpServer } from "@modelcontextprotocol/server";
import { StdioServerTransport } from "@modelcontextprotocol/server/stdio";
import { BrokerPipeClient } from "@windows-powershell-mcp/protocol";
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

  const server = new McpServer({
    name: "windows-powershell-mcp",
    version: "0.1.0"
  });
  registerPowerShellTools(server, broker);

  const transport = new StdioServerTransport();
  await server.connect(transport);
  process.stderr.write("[windows-powershell-mcp:stdio] connected to shared Windows broker\n");
}

main().catch(error => {
  process.stderr.write(
    `[windows-powershell-mcp:stdio:fatal] ${error instanceof Error ? error.stack : String(error)}\n`
  );
  broker.close();
  process.exitCode = 1;
});
