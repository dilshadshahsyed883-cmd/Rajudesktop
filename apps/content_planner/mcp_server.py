"""MCP stdio server following SceneBuilder's JSON-RPC transport model.

Supports handshake-era clients and SceneBuilder's modern per-request metadata
protocol. This process only queues work and reads results; the desktop app
worker owns audio downloading and Groq transcription.
"""
from __future__ import annotations

import json
import sys
from typing import Any

from .config import database_path
from .downloader import valid_url
from .store import Store

SERVER_INFO = {"name": "content-planner", "title": "Content Planner", "version": "0.1.0"}
MODERN_PROTOCOL = "2026-07-28"
LEGACY_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SUPPORTED_PROTOCOLS = (MODERN_PROTOCOL, *LEGACY_PROTOCOLS)
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
META_SERVER = "io.modelcontextprotocol/serverInfo"

INSTRUCTIONS = (
    "Submit YouTube links with submit_youtube_url. The Content Planner desktop app must "
    "be running to download audio only and transcribe it. Read the timestamped transcript "
    "with get_transcript. ChatGPT is responsible for selecting sections, exact timestamps, "
    "naming clips and planning scripts and scenes from selected clips only."
)

TOOLS = [
    {
        "name": "submit_youtube_url",
        "title": "Submit YouTube URL",
        "description": "Queue a YouTube URL in the Content Planner desktop app. The running desktop app downloads audio only and transcribes it with Groq. Returns the job ID.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "YouTube video URL"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_jobs",
        "title": "List Content Planner jobs",
        "description": "List recent YouTube audio-download and transcription jobs.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200}},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_job_status",
        "title": "Get job status",
        "description": "Get the current status, progress and error for a Content Planner job ID.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_transcript",
        "title": "Get timestamped transcript",
        "description": "Return the full Groq verbose_json transcript, including segment and word timestamps, for a completed job.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
]


def modern_version(params: dict[str, Any]) -> str | None:
    meta = params.get("_meta")
    if not isinstance(meta, dict):
        return None
    version = meta.get(META_VERSION)
    return version if isinstance(version, str) else None


def _success(request_id: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    version = modern_version(params)
    if version:
        result["resultType"] = "complete"
        result.setdefault("_meta", {})[META_SERVER] = SERVER_INFO
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _failure(request_id: Any, code: int, message: str, data: dict[str, Any] | None = None):
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _text(value: Any, is_error: bool = False) -> dict[str, Any]:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def call_tool(store: Store, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "submit_youtube_url":
        url = str(arguments.get("url", "")).strip()
        if not valid_url(url):
            return _text("A valid YouTube URL is required.", True)
        job = store.enqueue(url)
        return _text({
            "job_id": job["id"],
            "status": job["status"],
            "message": "Queued. Keep the Content Planner desktop app running.",
        })
    if name == "list_jobs":
        jobs = store.list_jobs(arguments.get("limit", 30))
        fields = ("id", "url", "status", "progress", "error", "created_at", "updated_at")
        return _text([{key: job.get(key) for key in fields} for job in jobs])
    if name == "get_job_status":
        job = store.get_job(str(arguments.get("job_id", "")))
        if not job:
            return _text("Job not found.", True)
        fields = ("id", "url", "status", "progress", "audio_path", "error",
                  "created_at", "updated_at")
        return _text({key: job.get(key) for key in fields})
    if name == "get_transcript":
        job_id = str(arguments.get("job_id", ""))
        job = store.get_job(job_id)
        if not job:
            return _text("Job not found.", True)
        transcript = store.get_transcript(job_id)
        if transcript is None:
            return _text(f"Transcript is not ready. Current status: {job['status']}.", True)
        return _text(transcript)
    return _text(f"Unknown tool: {name}", True)


def dispatch(store: Store, message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    if not isinstance(method, str) or request_id is None:
        return None
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return _failure(request_id, -32602, "Request params must be an object.")

    version = modern_version(params)
    if version and version not in SUPPORTED_PROTOCOLS:
        return _failure(
            request_id, -32022, "Unsupported protocol version",
            {"supported": list(SUPPORTED_PROTOCOLS), "requested": version},
        )
    if version == MODERN_PROTOCOL and META_CAPABILITIES not in params.get("_meta", {}):
        return _failure(
            request_id, -32602,
            f"A {MODERN_PROTOCOL} request must include {META_CAPABILITIES} in _meta.",
        )

    if method == "initialize":
        asked = params.get("protocolVersion")
        negotiated = asked if asked in LEGACY_PROTOCOLS else LEGACY_PROTOCOLS[0]
        result = {
            "protocolVersion": negotiated,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        }
    elif method == "server/discover":
        result = {
            "supportedVersions": list(SUPPORTED_PROTOCOLS),
            "capabilities": {"tools": {"listChanged": False}},
            "instructions": INSTRUCTIONS,
            "_meta": {META_SERVER: SERVER_INFO},
            "resultType": "complete",
        }
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _failure(request_id, -32602, "Tool arguments must be an object.")
        result = call_tool(store, str(name), arguments)
    else:
        return _failure(request_id, -32601, f"Method not found: {method}")
    return _success(request_id, result, params)


def serve(input_stream=None, output_stream=None) -> None:
    source = input_stream or sys.stdin
    sink = output_stream or sys.stdout
    store = Store(database_path())
    for raw_line in source:
        message: Any = None
        if len(raw_line) > 64 * 1024 * 1024:
            continue
        try:
            message = json.loads(raw_line)
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise ValueError("Expected a JSON-RPC 2.0 object")
            response = dispatch(store, message)
            if response is not None:
                sink.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
                sink.flush()
        except Exception as exc:
            request_id = message.get("id") if isinstance(message, dict) else None
            sink.write(json.dumps({
                "jsonrpc": "2.0", "id": request_id,
                "error": {"code": -32700, "message": str(exc)[:500]},
            }, ensure_ascii=False, separators=(",", ":")) + "\n")
            sink.flush()


if __name__ == "__main__":
    serve()
