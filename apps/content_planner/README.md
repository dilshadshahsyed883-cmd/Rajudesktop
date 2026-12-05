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
python -m pip install -r content_planner/requirements.txt "yt-dlp[default]>=2025.1.1"
```

Run the desktop app:

```powershell
python launchers/launch_content_planner.py
```

Run the MCP server in development mode:

```powershell
python launchers/launch_content_planner.py --mcp
```

## Windows distribution policy

**Always distribute Windows builds as one ZIP attachment. Do not publish or attach standalone `.exe` files.** The GitHub Actions workflow creates `ContentPlanner-Windows.zip`, which contains:

- `ContentPlanner.exe` — desktop interface and background processing worker.
- `ContentPlannerMCP.exe` — console MCP server for a compatible ChatGPT MCP host to launch over stdio.
- SHA-256 checksums for both executables.
- This README and a `QUICK-START.txt` setup guide.

The workflow uploads the ZIP as one Actions artifact and publishes the ZIP (plus its checksum) as the GitHub Release asset. When sharing a build in ChatGPT, attach the ZIP rather than individual executables. Extract the ZIP first, then register the absolute path to `ContentPlannerMCP.exe` in the MCP host configuration. The MCP executable and desktop app share the same database. Keep the desktop app open while jobs are being downloaded and transcribed.

The desktop app and MCP server share the same database under:

`%LOCALAPPDATA%\ContentPlanner\content_planner.db`

Audio and transcript files are stored in sibling `audio` and `transcripts` folders under that application-data directory. Groq credentials are stored using the operating system credential vault through Python keyring; they are not written to SQLite.

## MCP tools

- `submit_youtube_url(url)` — queue a YouTube URL for audio-only download and transcription.
- `list_jobs(limit?)` — list recent jobs and their current states.
- `get_job_status(job_id)` — inspect download/transcription status.
- `get_transcript(job_id)` — return the completed timestamped Groq transcript.

The MCP process only queues and reads jobs. The desktop app's worker performs downloads and transcription. If the app closes during a download, the job is re-queued on next launch and yt-dlp can resume its partial download. If it closes during a Groq request, the job is marked failed rather than silently repeating a potentially billable transcription.

## Tests

From `apps`:

```powershell
python -m unittest discover -s content_planner/tests -v
```

## Current V1 scope

The V1 source includes the local desktop worker, SQLite queue, Groq key setup, MCP stdio server and transcript retrieval. The Windows packaging workflow builds the desktop and MCP executables internally but distributes them only inside one ZIP attachment. A remote MCP relay for ChatGPT web is separate follow-up work; the local MCP executable requires a ChatGPT client that can launch local stdio servers and a running desktop app to process jobs.
