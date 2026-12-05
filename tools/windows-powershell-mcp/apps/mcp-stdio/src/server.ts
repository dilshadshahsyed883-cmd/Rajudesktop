import { McpServer } from "@modelcontextprotocol/server";
import { StdioServerTransport } from "@modelcontextprotocol/server/stdio";
import * as z from "zod/v4";
import {
  BrokerPipeClient,
  type BrokerMessage
} from "@windows-powershell-mcp/protocol";

const token = process.env.PS_MCP_BROKER_TOKEN ?? "";
const broker = new BrokerPipeClient({
  token,
  ...(process.env.PS_MCP_PIPE_NAME ? { pipeName: process.env.PS_MCP_PIPE_NAME } : {}),
  requestTimeoutMs: 30_000
});

const server = new McpServer({
  name: "windows-powershell-mcp",
  version: "0.1.0"
});

function textResult(value: unknown) {
  return {
    content: [{
      type: "text" as const,
      text: typeof value === "string" ? value : JSON.stringify(value, null, 2)
    }]
  };
}

function errorResult(error: unknown) {
  return {
    content: [{
      type: "text" as const,
      text: error instanceof Error ? error.message : String(error)
    }],
    isError: true
  };
}

function finalMessage(messages: BrokerMessage[]): BrokerMessage {
  const message = messages[messages.length - 1];
  if (!message) throw new Error("Broker returned an empty response.");
  if (message.type === "error") {
    throw new Error(typeof message.error === "string" ? message.error : "Broker request failed.");
  }
  return message;
}

async function callBroker(
  type: string,
  payload: Record<string, unknown> = {},
  options: { timeoutMs?: number; resolveOnJobAccepted?: boolean } = {}
): Promise<BrokerMessage> {
  const messages = await broker.request(type, payload, options);
  return finalMessage(messages);
}

server.registerTool(
  "powershell_session_create",
  {
    title: "Create PowerShell Session",
    description: "Create a persistent PowerShell session. Variables, imported modules and working directory remain available between commands.",
    inputSchema: z.object({
      name: z.string().min(1).max(128),
      cwd: z.string().min(1).max(32_768).optional()
    })
  },
  async ({ name, cwd }) => {
    try {
      const response = await callBroker("session.create", {
        name,
        ...(cwd ? { cwd } : {})
      });
      return textResult(response.session ?? response);
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_session_list",
  {
    title: "List PowerShell Sessions",
    description: "List persistent PowerShell sessions currently hosted by the shared Windows broker.",
    inputSchema: z.object({})
  },
  async () => {
    try {
      const response = await callBroker("session.list");
      return textResult(response.sessions ?? response);
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_session_close",
  {
    title: "Close PowerShell Session",
    description: "Close a persistent PowerShell session and release its in-memory state.",
    inputSchema: z.object({
      session_id: z.string().min(1).max(128)
    })
  },
  async ({ session_id }) => {
    try {
      return textResult(await callBroker("session.close", { session_id }));
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_execute",
  {
    title: "Execute PowerShell",
    description: "Execute a script in a persistent PowerShell session. Returns a job ID immediately; use powershell_job_wait, powershell_job_status and powershell_output_read to follow the job. Runs with the Windows user's privileges; it does not elevate.",
    inputSchema: z.object({
      session_id: z.string().min(1).max(128),
      script: z.string().min(1).max(1_000_000),
      timeout_ms: z.number().int().min(0).max(86_400_000).optional().default(120_000)
    })
  },
  async ({ session_id, script, timeout_ms }) => {
    try {
      const response = await callBroker(
        "command.execute",
        { session_id, script, timeout_ms },
        { timeoutMs: 30_000, resolveOnJobAccepted: true }
      );
      return textResult({
        jobId: response.jobId,
        sessionId: response.sessionId,
        status: "accepted",
        followUp: [
          "powershell_job_wait",
          "powershell_job_status",
          "powershell_output_read"
        ]
      });
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_job_status",
  {
    title: "PowerShell Job Status",
    description: "Get the current or final state of a PowerShell job.",
    inputSchema: z.object({
      job_id: z.string().min(1).max(128)
    })
  },
  async ({ job_id }) => {
    try {
      return textResult(await callBroker("job.status", { job_id }));
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_job_wait",
  {
    title: "Wait for PowerShell Job",
    description: "Wait for a PowerShell job to reach a terminal state, up to 60 seconds, then return its final status.",
    inputSchema: z.object({
      job_id: z.string().min(1).max(128),
      timeout_ms: z.number().int().min(0).max(60_000).optional().default(30_000)
    })
  },
  async ({ job_id, timeout_ms }) => {
    try {
      return textResult(await callBroker(
        "job.wait",
        { job_id, timeout_ms },
        { timeoutMs: timeout_ms + 5_000 }
      ));
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_output_read",
  {
    title: "Read PowerShell Output",
    description: "Read buffered stdout, stderr, warnings and other stream events for a job after a sequence cursor.",
    inputSchema: z.object({
      job_id: z.string().min(1).max(128),
      after_sequence: z.number().int().min(0).optional().default(0),
      limit: z.number().int().min(1).max(500).optional().default(100)
    })
  },
  async ({ job_id, after_sequence, limit }) => {
    try {
      return textResult(await callBroker("job.output.read", {
        job_id,
        after_sequence,
        limit
      }));
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_job_cancel",
  {
    title: "Cancel PowerShell Job",
    description: "Request cancellation of a running PowerShell job owned by this MCP connection.",
    inputSchema: z.object({
      job_id: z.string().min(1).max(128)
    })
  },
  async ({ job_id }) => {
    try {
      return textResult(await callBroker("command.cancel", { job_id }));
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_status",
  {
    title: "Windows MCP Status",
    description: "Check the local broker, worker, connected client count and active PowerShell jobs.",
    inputSchema: z.object({})
  },
  async () => {
    try {
      return textResult(await callBroker("broker.status"));
    } catch (error) {
      return errorResult(error);
    }
  }
);

server.registerTool(
  "powershell_capabilities",
  {
    title: "Windows MCP Capabilities",
    description: "List the operations currently supported by the local Windows PowerShell broker.",
    inputSchema: z.object({})
  },
  async () => {
    try {
      return textResult(await callBroker("broker.capabilities"));
    } catch (error) {
      return errorResult(error);
    }
  }
);

async function main(): Promise<void> {
  await broker.connect();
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
