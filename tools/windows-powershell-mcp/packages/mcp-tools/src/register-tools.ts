import type { McpServer } from "@modelcontextprotocol/server";
import * as z from "zod/v4";
import {
  BrokerPipeClient,
  type BrokerMessage
} from "@windows-powershell-mcp/protocol";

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
  broker: BrokerPipeClient,
  type: string,
  payload: Record<string, unknown> = {},
  options: { timeoutMs?: number; resolveOnJobAccepted?: boolean } = {}
): Promise<BrokerMessage> {
  const messages = await broker.request(type, payload, options);
  return finalMessage(messages);
}

export function registerPowerShellTools(
  server: McpServer,
  broker: BrokerPipeClient
): void {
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
        const response = await callBroker(broker, "session.create", {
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
        const response = await callBroker(broker, "session.list");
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
        return textResult(await callBroker(broker, "session.close", { session_id }));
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
          broker,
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
        return textResult(await callBroker(broker, "job.status", { job_id }));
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
          broker,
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
        return textResult(await callBroker(broker, "job.output.read", {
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
        return textResult(await callBroker(broker, "command.cancel", { job_id }));
      } catch (error) {
        return errorResult(error);
      }
    }
  );

  server.registerTool(
    "powershell_events_read",
    {
      title: "Read Windows Events",
      description: "Read unacknowledged events published by Windows PowerShell scripts or local applications. Events remain available across broker restarts.",
      inputSchema: z.object({
        after_sequence: z.number().int().min(0).optional().default(0),
        limit: z.number().int().min(1).max(500).optional().default(100)
      })
    },
    async ({ after_sequence, limit }) => {
      try {
        return textResult(await callBroker(broker, "event.read", {
          after_sequence,
          limit
        }));
      } catch (error) {
        return errorResult(error);
      }
    }
  );

  server.registerTool(
    "powershell_events_wait",
    {
      title: "Wait for Windows Events",
      description: "Wait up to 60 seconds for new unacknowledged Windows events, then return available events.",
      inputSchema: z.object({
        after_sequence: z.number().int().min(0).optional().default(0),
        limit: z.number().int().min(1).max(500).optional().default(100),
        timeout_ms: z.number().int().min(0).max(60_000).optional().default(30_000)
      })
    },
    async ({ after_sequence, limit, timeout_ms }) => {
      try {
        return textResult(await callBroker(
          broker,
          "event.wait",
          { after_sequence, limit, timeout_ms },
          { timeoutMs: timeout_ms + 5_000 }
        ));
      } catch (error) {
        return errorResult(error);
      }
    }
  );

  server.registerTool(
    "powershell_event_ack",
    {
      title: "Acknowledge Windows Event",
      description: "Acknowledge an event for this stable MCP client identity so it will not be returned again to this client.",
      inputSchema: z.object({
        event_id: z.string().min(1).max(128)
      })
    },
    async ({ event_id }) => {
      try {
        return textResult(await callBroker(broker, "event.ack", { event_id }));
      } catch (error) {
        return errorResult(error);
      }
    }
  );

  server.registerTool(
    "powershell_event_publish",
    {
      title: "Publish Windows Event",
      description: "Publish a structured event from a local Windows script or desktop application into the shared durable event queue.",
      inputSchema: z.object({
        source: z.string().min(1).max(128),
        event_type: z.string().min(1).max(128),
        severity: z.enum(["debug", "info", "success", "warning", "error"]).optional().default("info"),
        event_payload: z.record(z.string(), z.unknown()).optional().default({})
      })
    },
    async ({ source, event_type, severity, event_payload }) => {
      try {
        return textResult(await callBroker(broker, "event.publish", {
          source,
          event_type,
          severity,
          event_payload
        }));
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
        return textResult(await callBroker(broker, "broker.status"));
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
        return textResult(await callBroker(broker, "broker.capabilities"));
      } catch (error) {
        return errorResult(error);
      }
    }
  );
}
