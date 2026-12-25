Multi-Segment Extractor V1.5

1. Install Python 3.10+ (with tkinter) and FFmpeg/FFprobe. For FFmpeg, run
   winget install --id Gyan.FFmpeg -e
   in PowerShell, then reopen the terminal, or put the two EXEs in tools/.
2. Extract this ZIP into a writable folder. Run SETUP.bat once (creates .venv,
   installs current yt-dlp). Run START.bat.
3. Choose Local Video or YouTube URL, actual GPU scan-result.json, output folder,
   parallel count (1–6, default 3), then Add to Queue. The first job starts
   automatically. Add more jobs while it runs.
4. Select a completed job and Open Results for separate MP4s and performance.json.
   Each run has its own folder. Pause Queue stops new jobs from starting; the
   active job continues. Cancel Active cancels the current job; unless paused,
   the next job starts. Remove Selected removes pending jobs only. Queue state
   is session-only; JSON inputs are snapshotted on enqueue.

GPU schema: state=review, source_sha256 (64 lowercase hex), duration_ms (integer),
ranges with integer start_ms/end_ms, optional origin/performance fields.
The included sample is illustrative only; use your own real scan-result.json.
Local mode verifies SHA256. Hash mismatch override remains explicitly optional.
Both modes log a warning if actual and JSON durations differ by more than 2 seconds.
Valid clips continue; clips ending beyond the actual source duration are skipped,
with original clip numbering preserved. The report lists skipped clips and warnings.
YouTube mode cannot verify the exact full source hash without full downloading.
Use the same authorized source video as the GPU scan: a duration warning does not
prove that timestamps align. The ZIP root folder is multi_segment_extractor.

YouTube: metadata fetched once via yt-dlp. V1.2 prioritizes MP4-compatible direct
HTTP streams, even if this means selecting a lower resolution than a segmented
alternative. If byte-range support or playlist initialization fails, tries another
candidate. The report lists attempted and selected format IDs, protocols, codecs
and resolution without signed media URLs. Direct streams use shared byte-range
cache. Supported finite, unencrypted HLS media playlists (MPEG-TS or fMP4,
including explicit byte ranges) and DASH with explicit fragment durations/init
are handled by downloading only intersecting segments. Overlaps reuse cached
segments. No full-download fallback; near-full selections can fail the guard.
No generic DASH MPD parsing, HLS master/discontinuous/DRM streams or live streams.
Fallback applies to initialization, not failures occurring after extraction starts.
Network figures count selected origin media response-body bytes, excluding
manifest/metadata and failed candidate requests, TLS/HTTP overhead and unread
buffered bytes. For segmented streams total byte size and savings percent may be
unknown; segment counts and downloaded bytes are reported instead. Temporary
cache removed after processing. See V1.3 reusable direct-stream cache below. No cookies/DRM bypass implemented.

Stream copy does not re-encode; source codecs/resolution preserved if MP4 supports
those codecs. Start may snap back to a keyframe; exact timestamp alignment not
verified. Actual output duration, duration difference and codecs are reported.
No silent accurate-encode fallback. A clip can fail if incompatible with MP4.
YouTube streaming may fail due to format availability, authorization, rate limits,
yt-dlp changes or missing JavaScript runtime. Install Deno if yt-dlp requires it.

CLI example (after setup):
.venv\Scripts\python.exe engine.py --mode local --source "D:\video.mp4" --json "D:\scan-result.json" --output "D:\clips" --parallel 3

Repository reference: dilshadshahsyed883-cmd/clipcutter, main,
ClipCutterGPU/worker/extractor/runner.py lines 97–101.
No repository, web or GPU changes. No EXE built. Live YouTube/Windows GUI testing
requires your PC. Use only media you have permission to extract.

V1.3 changes:
- Independent per-block locks and pooled HTTP connections for direct streams.
  Retry transient connection failures and incomplete byte ranges up to 2 times.
  Video block setting: 256/512/1024/2048 KiB (default 512); audio blocks capped
  at 128 KiB. Actual block sizes may be smaller for small sources.
- Failed clips retry automatically (default 2 retries, adjustable 0–3); completed
  clips are not reprocessed within the job. Report separates short video from
  missing audio, lists attempt errors and duration warnings.
- Progress bar counts resolved clips, not estimated FFmpeg frame progress.
  Live origin payload counter includes retry/candidate bytes seen in this job;
  final report selected-stream payload uses the original measurement scope.
- Optional reusable direct-stream data cache under
  %LOCALAPPDATA%\MultiSegmentExtractor\media-cache-v13. Cache key binds the
  exact resolved URL, headers, size, block size and strong ETag if available.
  Eligible sources require a strong ETag or an unexpired Googlevideo signed
  URL. Refreshed signed URLs may cause a miss. No signed URLs saved in filenames
  or report. Cache is pruned before/after jobs (1 GiB target, 24-hour age);
  active job may temporarily exceed target. Clear Cache works while idle.
  HLS/DASH cache remains shared within a job only. Run one app instance at a time.
- Partial-only guard counts unique requested blocks, including disk cache hits.
  Network retries may increase transferred bytes. No full-download fallback.
- Stream copy remains keyframe-dependent: no promise of frame-perfect cuts.
  Duration deviations above 500 ms are marked, not silently re-encoded.
- Live speed and YouTube compatibility must be benchmarked again on your PC.

V1.4 changes:
- GUI defaults to Accurate: FFmpeg accurate seek, CPU H.264 CRF 18/AAC encoding,
  original dimensions retained. Re-encoding is lossy and slower than Fast.
  Outputs must be within 120 ms of requested video duration to pass. Actual
  source frame offset is not verified per clip; source frame timing matters.
- Fast preserves V1.3 stream copy, with keyframe-dependent duration.
- Smart (experimental) uses copy only for verified aligned local keyframes;
  otherwise uses Accurate. If copy duration is outside tolerance, it encodes.
  Boundary-only GOP stitching is not implemented; YouTube Smart uses Accurate.
- Audio toggle: separate remote audio is not opened when disabled; muxed
  streams may still contain audio payload, but outputs have no audio.
- History retains up to 100 terminal jobs in LOCALAPPDATA\MultiSegmentExtractor\history.json;
  queued jobs remain session-only. Existing media cache directory is unchanged.
- Logs and performance.json include disk cache hit rate (hits / requested unique
  direct blocks), reused bytes, selected-stream payload savings, actual strategy.
- CLI: add --cut-mode accurate or --cut-mode smart; --no-audio disables audio.
  CLI default remains fast for compatibility.
- Tests: local non-keyframe first-frame comparisons, direct split HTTP, HLS TS,
  HLS fMP4 and explicit DASH accurate mode, audio off, queue history.
- Live YouTube accuracy and Windows GUI not verified here. Use matching source
  and GPU JSON; duration mismatch warning means content alignment is unverified.

V1.5 changes:
- Default YouTube maximum height 1080p; options 480/720/1080/1440/2160.
  Prefer direct streams, highest allowed height, and H.264 within that height.
  No silent selection above cap; local source dimensions unchanged.
- Accurate/Smart Auto encoder probes real NVENC encoding with a short synthetic
  clip. If unavailable, uses CPU H.264; per-clip NVENC failure falls back to CPU
  without consuming an extra retry. CPU decoding remains in use. Encoded outputs
  are lossy. Fast stays stream copy. CPU threads per FFmpeg codec limited.
- Direct YouTube accurate retries seek earlier (2s then 8s pre-roll) and trim
  output; no artificial padding. Validation still rejects >120 ms deviation.
- Rotating Googlevideo signed URL cache identity: requires HTTPS, unexpired URL,
  media id, itag, lmt, matching content length, and matching first/last 4 KiB
  sample fingerprint; headers and strong ETag (if present) also bind the cache.
  Otherwise falls back to exact-URL identity. This is a best-effort cache
  identity check, not a full-source hash. Old exact-URL blocks can miss once.
  Each eligible discovery fetches 8193 payload bytes before cache reuse.
- Live FFmpeg clip progress, recent origin payload MB/s, true terminal status
  in queue log. Progress measures output timestamps, not elapsed job time.
- Report adds selected encoder per clip, metadata/encoder probe times, prepare/
  FFmpeg/output probe elapsed times, direct request elapsed sums. FFmpeg time
  includes simultaneous fetching, decoding, encoding and muxing; independent
  decoder/encoder-only times are not measured. Concurrent sums are not wall time.
- CLI options --max-height 1080 --encoder auto (or cpu). Existing history loads
  with default settings; new queue items snapshot these settings.
- Live YouTube, Windows and actual NVENC performance still require PC tests.

Manual range authoring: choose Manual instead of GPU JSON, then Select Segments. Source duration is detected automatically; Start and End sliders and editable time fields select each range. Add, update, remove or clear ranges, then Use Segments and Add to Queue. Save JSON exports a compatible scan result. Local manual selection computes the actual SHA256; remote YouTube hashes are not verified. The sample JSON at the application root is illustrative only.
