import json
import tempfile
import unittest
from pathlib import Path

from content_planner.mcp_server import (
    META_CAPABILITIES, META_VERSION, MODERN_PROTOCOL, dispatch, call_tool,
)
from content_planner.store import Store


class McpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "test.db")

    def test_initialize_and_tool_catalogue(self):
        result = dispatch(self.store, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25"},
        })
        self.assertEqual(result["result"]["serverInfo"]["name"], "content-planner")
        tools = dispatch(self.store, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {tool["name"] for tool in tools["result"]["tools"]}
        self.assertIn("submit_youtube_url", names)
        self.assertIn("get_transcript", names)

    def test_modern_protocol_discovery(self):
        discovered = dispatch(self.store, {
            "jsonrpc": "2.0", "id": 1, "method": "server/discover",
            "params": {"_meta": {
                META_VERSION: MODERN_PROTOCOL,
                META_CAPABILITIES: {},
            }},
        })
        self.assertIn(MODERN_PROTOCOL, discovered["result"]["supportedVersions"])
        self.assertEqual(discovered["result"]["resultType"], "complete")

    def test_modern_request_requires_client_capabilities(self):
        result = dispatch(self.store, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/list",
            "params": {"_meta": {META_VERSION: MODERN_PROTOCOL}},
        })
        self.assertEqual(result["error"]["code"], -32602)

    def test_submit_and_status(self):
        result = call_tool(self.store, "submit_youtube_url", {
            "url": "https://youtu.be/abc123"
        })
        job = json.loads(result["content"][0]["text"])
        self.assertEqual(job["status"], "queued")
        status = call_tool(self.store, "get_job_status", {"job_id": job["job_id"]})
        self.assertIn("queued", status["content"][0]["text"])

    def test_reject_invalid_url(self):
        result = call_tool(self.store, "submit_youtube_url", {
            "url": "https://example.com/video"
        })
        self.assertTrue(result["isError"])


if __name__ == "__main__":
    unittest.main()
