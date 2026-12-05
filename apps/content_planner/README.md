# Content Planner

A Windows desktop companion that accepts YouTube links from ChatGPT through MCP, downloads **audio only**, transcribes it with Groq, and returns the timestamped transcript to ChatGPT.

## Responsibility boundary

- **Content Planner desktop app:** receive queued jobs from the shared SQLite database, download audio only through the existing Smart Media Manager downloader, send audio to Groq, and persist the transcript.
- **MCP server:** expose job submission, status, listing and transcript retrieval to ChatGPT over stdio.
- **ChatGPT:** analyze returned transcripts, choose moments and exact timestamps, name selected clips, and plan scripts/scenes only from selected clips. The desktop app does not select clips or generate scripts/scenes.

## Reused project implementations

- Downloader: `smart_media_manager.youtube_downloader.download_video`, called with `mode="Audio Only"` and MP3 output. This preserves the existing yt-dlp format selector, FFmpeg discovery, progress hooks and download behavior.
- Groq contract: adapted from `voice_clone/edge_tts/groq_byok.py`: Groq OpenAI-compatible transcription endpoint, `whisper-large-v3-turbo`, `verbose_json`, segment and word timestamp granularities.
- MCP: follows SceneBuilder's stdio transport model: newline-delimited JSON-RPC 2.0, legacy `initialize`, modern `server/discover`, `ping`, `tools/list` and `tools/call`. The editor-specific Concat backend is not imported.

## Run from the `apps` directory

Install dependencies:

```powershell
python -m pip install -r content_planner/requirements.txt
```

Run the desktop app:

```powershell
python -m content_planner
```

Run the MCP server as a separate process (ChatGPT's local MCP client launches this command):

```powershell
python -m content_planner.mcp_server
```

Configure the MCP client with the absolute path to your Python interpreter and set its working directory to this repository's `apps` directory. Example shape:

```json
{
  "mcpServers": {
    "content-planner": {
      "command": "C:\\Python\\python.exe",
      "args": ["-m", "content_planner.mcp_server"],
      "cwd": "C:\\path\\to\\Rajudesktop\\apps"
    }
  }
}
```

The desktop app and MCP server share the same database under:

`%LOCALAPPDATA%\ContentPlanner\content_planner.db`

Audio and transcript files are stored in sibling `audio` and `transcripts` folders under that application-data directory. Groq credentials are stored using the operating system credential vault through Python keyring; they are not written to SQLite.

## MCP tools

- `submit_youtube_url(url)` — queue a YouTube URL for audio-only download and transcription.
- `list_jobs(limit?)` — list recent jobs and their current states.
- `get_job_status(job_id)` — inspect download/transcription status.
- `get_transcript(job_id)` — return the completed timestamped Groq transcript.

The MCP process only queues and reads jobs. The desktop app's worker performs downloads and transcription. Keep the desktop app running while jobs are processed. If the app closes during a download, the job is re-queued on next launch and yt-dlp can resume its partial download. If it closes during a Groq request, the job is marked failed rather than silently repeating a potentially billable transcription.

## Tests

From `apps`:

```powershell
python -m unittest discover -s content_planner/tests -v
```

## Current V1 scope

This first implementation provides the local desktop worker, SQLite queue, Groq key setup, MCP stdio server and transcript retrieval. A packaged single-file Windows EXE, installer/release workflow, remote MCP relay and automatic ChatGPT cloud connectivity are separate follow-up work. ChatGPT must be configured to launch the local MCP server, and local MCP access requires the desktop computer to be available.
