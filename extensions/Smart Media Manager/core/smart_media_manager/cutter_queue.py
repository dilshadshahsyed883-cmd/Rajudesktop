"""Unified local/YouTube cutter pipeline. New jobs publish completed clips into a shared output directory."""
from __future__ import annotations

import json
import re
import subprocess
import threading
import os
import tempfile
import unicodedata
from dataclasses import replace
import uuid
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from smart_media_manager.clip_output import publish_clip, validate_output
from smart_media_manager.youtube_downloader import ffmpeg_paths, valid_url
from video_clip_cutter.core import (
    prepare_job, process_job, parse_duration, RESERVED_NAMES, Cancelled,
    find_executable,
)

VIDEO_TYPES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".ts"}
CLIP_QUALITIES = ("720p", "1080p")
# A missing quality on old persisted jobs (or snapshot download jobs)
# retains the old uncapped behavior.
LEGACY_DOWNLOAD_FORMAT = "bv[ext=mp4]/bv"

# Windows 10's built-in media stack is broadly compatible with H.264 8-bit
# 4:2:0 MP4. AV1/HEVC/VP9 and higher-bit-depth H.264 are converted so newly
# generated clips can play and produce Explorer thumbnails without extra codecs.
WINDOWS_H264_PIXEL_FORMATS = {"yuv420p", "yuvj420p"}


def probe_video_stream(source: Path, ffprobe: str | None = None) -> dict:
    """Return the first video stream's codec and pixel format using FFprobe."""
    executable = ffprobe or find_executable("ffprobe")
    command = [
        executable, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,pix_fmt,profile,width,height",
        "-of", "json", str(source),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=45, check=False,
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Could not inspect the source video codec: {exc}") from exc
    if result.returncode:
        detail = (result.stderr or "").strip()[-400:]
        raise RuntimeError("FFprobe could not inspect the source video codec"
                           + (f": {detail}" if detail else "."))
    try:
        streams = json.loads(result.stdout).get("streams") or []
    except (TypeError, ValueError) as exc:
        raise RuntimeError("FFprobe returned invalid video-stream information.") from exc
    if not streams or not isinstance(streams[0], dict):
        raise RuntimeError("The selected source has no readable video stream.")
    return streams[0]


def windows_fast_copy_compatible(stream: dict) -> bool:
    """Only copy H.264 8-bit 4:2:0 streams directly into Windows-friendly MP4."""
    return (
        str(stream.get("codec_name", "")).lower() == "h264"
        and str(stream.get("pix_fmt", "")).lower() in WINDOWS_H264_PIXEL_FORMATS
    )


def _export_status(stream: dict, fast_copy: bool) -> str:
    codec = str(stream.get("codec_name") or "unknown").upper()
    pixel_format = str(stream.get("pix_fmt") or "unknown")
    if fast_copy:
        return "Fast Copy: Windows-compatible H.264 source"
    return f"Converting {codec}/{pixel_format} to Windows-compatible H.264"


def source_format(quality=None):
    """Download ONLY a video-only stream, preferring the selected quality.

    Strict bestvideo (bv) excludes audio tracks: no separate audio download
    or FFmpeg merge. If YouTube only offers muxed formats, fail rather than
    downloading audio unexpectedly.
    """
    if quality is None:
        return LEGACY_DOWNLOAD_FORMAT
    if quality not in CLIP_QUALITIES:
        raise ValueError("Video quality must be 720p or 1080p")
    cap = "[height<=" + quality[:-1] + "]"
    return f"bv{cap}[ext=mp4]/bv{cap}/{LEGACY_DOWNLOAD_FORMAT}"



def safe_name(value: str) -> str:
    result = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", unicodedata.normalize("NFC", str(value)))
    result = re.sub(r"\s+", " ", result).strip(" .")[:85].rstrip(" .")
    result = result or "Video"
    if result.split(".")[0].rstrip().upper() in RESERVED_NAMES | {"COM¹", "COM²", "COM³", "LPT¹", "LPT²", "LPT³"}:
        result = "Video " + result
    while len(result.encode("utf-8")) > 180 or len(result.encode("utf-16-le")) > 170:
        result = result[:-1]
    return result.rstrip(" .")


def new_job(source: str, kind: str, duration: str, output: str,
            keyword: str = "", quality: str = "720p") -> dict:
    if kind not in ("Local", "YouTube"):
        raise ValueError("Unknown input type")
    if kind == "YouTube":
        if not valid_url(source):
            raise ValueError("Invalid YouTube link")
        parsed = urlparse(source)
        video_id = parse_qs(parsed.query).get("v", [""])[0] or parsed.path.rstrip("/").split("/")[-1]
        default_name = "YouTube " + safe_name(video_id)[:28]
    else:
        if not Path(source).is_file() or Path(source).suffix.lower() not in VIDEO_TYPES:
            raise ValueError("Select an existing supported video file")
        default_name = Path(source).stem
    parse_duration(duration)
    if quality not in CLIP_QUALITIES:
        raise ValueError("Video quality must be 720p or 1080p")
    if not str(output).strip():
        raise ValueError("Choose an output folder")
    return {"id": uuid.uuid4().hex, "source": source, "kind": kind,
            "keyword": safe_name(keyword or default_name), "duration": str(duration),
            "quality": quality, "output": str(Path(output).expanduser().resolve()),
            "output_layout": "shared",
            "status": "Queued", "progress": 0, "attempt": 0}


def job_output(job: dict) -> Path:
    root = Path(job["output"]).expanduser()
    if job.get("output_layout") == "shared":
        return root
    label = f'{safe_name(job["keyword"])} [{job["id"][:8]}]'
    if job.get("attempt", 0):
        label += f' retry-{int(job["attempt"])}'
    return root / label


def download_source(job: dict, cache_root: Path, cancel: threading.Event, notify) -> Path:
    """Download permitted YouTube content for later local cutting; resume partial files."""
    import yt_dlp
    if not valid_url(job["source"]):
        raise ValueError("Invalid YouTube URL")
    folder = cache_root / job["id"]
    folder.mkdir(parents=True, exist_ok=True)
    finished = [p for p in folder.glob("source.*")
                if p.is_file() and p.suffix.lower() in VIDEO_TYPES and p.stat().st_size]
    if finished:
        notify("Downloading", 100, "Reusing downloaded video")
        return finished[0]
    ffmpeg, _ = ffmpeg_paths()

    def progress_hook(data):
        if cancel.is_set():
            raise RuntimeError("Download cancelled")
        downloaded = float(data.get("downloaded_bytes") or 0)
        total = float(data.get("total_bytes") or data.get("total_bytes_estimate") or 0)
        if total:
            notify("Downloading", min(99, round(100 * downloaded / total)), "Downloading video")

    opts = {
        "format": source_format(job.get("quality")),
        "outtmpl": str(folder / "source.%(ext)s"),
        "noplaylist": True, "continuedl": True, "overwrites": False,
        # One video-only stream: no audio formats, no remux step.
        "progress_hooks": [progress_hook], "quiet": True,
    }
    if ffmpeg:
        opts["ffmpeg_location"] = str(Path(ffmpeg).parent)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(job["source"], download=True)
        if not info:
            raise RuntimeError("YouTube returned no downloadable video")
    if cancel.is_set():
        raise RuntimeError("Download cancelled")
    finished = [p for p in folder.glob("source.*")
                if p.is_file() and p.suffix.lower() in VIDEO_TYPES and p.stat().st_size]
    if not finished:
        raise RuntimeError("Download completed but no source video was found")
    notify("Downloading", 100, "Download complete; cutting next")
    return finished[0]


def _cut_source(job: dict, source: Path, cancel: threading.Event, notify) -> tuple[int, Path]:
    """Cut only complete-length clips; never write a shorter final remainder.

    This rule belongs to Smart Media Manager. The independent video cutter
    retains its original behavior for short final segments.
    """
    if cancel.is_set():
        raise RuntimeError("Cancelled")
    folder = job_output(job)
    prepared = prepare_job(Path(source), folder, job["keyword"], job["duration"])
    full_clips = int(prepared.total // prepared.step)
    prepared = replace(prepared, total=prepared.step * full_clips)
    if not full_clips:
        notify("Cutting", 100, "Skipped video shorter than requested clip duration")
        return 0, folder
    if job.get("quality") is not None and job["quality"] not in CLIP_QUALITIES:
        raise ValueError("Video quality must be 720p or 1080p")
    # Stream copy only: no decode/re-encode, scaling or audio track.
    # YouTube quality limits the source download; PC inputs retain source
    # resolution. Segment boundaries are keyframe-aligned, not exact seconds.
    stream = probe_video_stream(Path(source))
    fast_copy = windows_fast_copy_compatible(stream)
    notify("Cutting", 0, _export_status(stream, fast_copy))
    clips = process_job(
        prepared, cancel=cancel, include_audio=False, fast_copy=fast_copy,
        windows_compatible=not fast_copy,
        progress=lambda i, n, path:
            notify("Cutting", round(i * 100 / n), f"Clip {i}/{n}: {path.name}"),
    )
    notify("Cutting", 100, f"Saved {len(clips)} Windows-compatible silent MP4 clips")
    return len(clips), folder


def execute_job(job: dict, cancel: threading.Event, notify, cache_root: Path) -> tuple[int, Path]:
    """Original single-job API, using the Smart Media Manager full-length policy."""
    if cancel.is_set():
        raise RuntimeError("Cancelled")
    source = (download_source(job, cache_root, cancel, notify)
              if job["kind"] == "YouTube" else Path(job["source"]))
    return cut_source(job, source, cancel, notify)


def cut_source(job: dict, source: Path, cancel: threading.Event, notify) -> tuple[int, Path]:
    if job.get("output_layout") != "shared":
        return _cut_source(job, source, cancel, notify)
    if cancel.is_set():
        raise RuntimeError("Cancelled")
    if job.get("quality") is not None and job["quality"] not in CLIP_QUALITIES:
        raise ValueError("Video quality must be 720p or 1080p")
    destination = validate_output(job_output(job))
    cache = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "SmartMediaManager" / "cutter_staging"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=job["id"] + "-", dir=cache) as staging:
        # process_job calls progress only for closed, probed full-length segments.
        # Publish each one immediately so cancellation keeps finished clips.
        prepared = prepare_job(Path(source), Path(staging), job["keyword"], job["duration"])
        full_clips = int(prepared.total // prepared.step)
        prepared = replace(prepared, total=prepared.step * full_clips)
        if not full_clips:
            notify("Cutting", 100, "Skipped video shorter than requested clip duration")
            return 0, destination
        published = []
        def progress(index, total, clip):
            if cancel.is_set():
                raise Cancelled(f"Cancelled. {len(published)} completed clip(s) kept.")
            target = publish_clip(clip, destination, prepared.step)
            published.append(target)
            notify("Cutting", round(index * 100 / total), f"Clip {index}/{total}: {target.name}")
        stream = probe_video_stream(Path(source))
        fast_copy = windows_fast_copy_compatible(stream)
        notify("Cutting", 0, _export_status(stream, fast_copy))
        process = None
        def remember_process(value):
            nonlocal process
            if value is not None:
                process = value
        try:
            process_job(
                prepared, cancel=cancel, include_audio=False, fast_copy=fast_copy,
                windows_compatible=not fast_copy,
                progress=progress, process_callback=remember_process,
            )
        finally:
            # Publication/probe/disk errors must not leave FFmpeg writing after
            # its staging directory is released (especially on Windows).
            if process is not None and process.poll() is None:
                process.kill()
                process.wait(timeout=5)
        if cancel.is_set():
            raise Cancelled(f"Cancelled. {len(published)} completed clip(s) kept.")
        notify("Cutting", 100, f"Saved {len(published)} Windows-compatible silent MP4 clips")
        return len(published), destination
