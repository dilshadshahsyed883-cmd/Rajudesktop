SMART MEDIA MANAGER — 5 TAB COMPACT SOURCE PACKAGE

Run START.bat after extracting the complete ZIP. No EXE build required.
The five original tools use their existing engines. Main and tool title banners are removed; compact equal-width navigation supports Ctrl+1–5, active-job indicators, retained page state and background processing.

Video Clip Cutter: Add Files selects one or more local videos; Add Folder recursively scans a selected folder and its nested folders. Each local selection becomes one durable parent job with per-file status. Duplicate paths in a selection or an active job are skipped. A distinct nested output directory is excluded from scanning to avoid reprocessing exports; directory links/junctions are not followed. Unreadable directories are reported. Double-click a job to see the paginated file list. Completed source files are skipped on retry; an interrupted source may be processed again, and previously published clips are retained. Existing single-file queue records remain compatible. YouTube link queue semantics are unchanged.

All source files are bundled and checked at startup. This is a locally modified source package, not a new GitHub commit. If a modified bundled file is missing or altered, re-extract the ZIP. Python 3.10+ with Tk (3.12 recommended) is required. First-time dependency and FFmpeg setup may require internet. Persistent settings, queues, tools and caches remain in %LOCALAPPDATA%\SmartMediaManager. Extractor migration and pending-job close confirmation are retained. Extractor pending jobs are not restored after restart, as in the original V1.5.

Verification: 10 unit tests pass, including 521 nested files as one job and retry skipping completed children. Linux virtual-display Tk smoke checks passed for five tabs, grouped queue with mocked cutting, persisted per-file status, tab switching and resizing. Windows START.bat and actual media workflow have not been tested on Windows.

Multi-Segment Extractor: choose GPU JSON or Manual. In Manual mode select the source, click Select Segments, drag Start/End sliders or type seconds / HH:MM:SS.mmm, then Add Segment. Select a row to update or remove it. Use Segments sends the list to the existing queue; Save JSON exports the same scan-result format. Local sources are hashed in the background; YouTube uses metadata without full-file hashing. The app-folder sample-scan-result.json is a format example with placeholder SHA256 and duration; it is not tied to a real video. Replace those values for actual local extraction or use Manual to generate valid JSON automatically.


BATCH JSON MODE

1. Open START.bat and select Multi-Segment Extractor.
2. Select Batch JSON beside GPU JSON / Manual.
3. Browse to sample-batch.json in this folder, or your own JSON.
4. Select Output folder and click Add to Queue.

One JSON can include up to 100 YouTube video entries and 10,000 clips total.
Each video has url and segments. Each segment has start, end, and optional name.
Times accept seconds (50 or 50.125), MM:SS, or HH:MM:SS.mmm.
The sample includes 3 videos / 5 clips from the Joe Buck source plan.
C5 is archival material from May 2024. The unverified Aikman reference is excluded.

The app validates the ENTIRE JSON before adding jobs. No manual source URL,
GPU scan, SHA256, or full-video duration is required in Batch JSON mode.
It reuses the existing extractor: source videos run through the queue in order;
Parallel clips controls clips within each video. Metadata is resolved when each
job starts. A failed video does not prevent the next queued video from running.
Out-of-bounds clips are reported/skipped against the actual video duration.

Each video job creates a new extraction folder to avoid overwriting old exports.
An optional name produces clip_0001_C1_Fan_Response.mp4 (safe characters only).
Existing GPU JSON and manual range modes remain available.

Extract a fresh complete ZIP folder and launch its START.bat; do not mix core
files from different releases. The bundled source manifest has been updated.
Windows GUI and live YouTube extraction have not been tested in this update.


WINDOWS-COMPATIBLE BATCH CUTTER OUTPUT

The integrated Video Clip Cutter inspects each source's video codec before cutting.
H.264 8-bit 4:2:0 sources are stream-copied. AV1, HEVC, VP9, 10-bit and other
incompatible sources are converted to H.264/yuv420p (CRF 18, veryfast) for
Windows Media Player compatibility and Explorer video thumbnails. Output clips
remain silent and retain source dimensions, except odd dimensions are rounded
down to an even size. Existing exported clips are not modified.
