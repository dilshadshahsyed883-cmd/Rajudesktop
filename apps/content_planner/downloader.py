"""Audio-only YouTube download adapter over Smart Media Manager's engine."""
from __future__ import annotations

import threading
from pathlib import Path

from smart_media_manager.youtube_downloader import download_video, valid_url

from .config import audio_dir


def download_audio(url: str, job_id: str, progress=None) -> Path:
    if not valid_url(url):
        raise ValueError("Enter a valid YouTube URL.")
    destination = audio_dir() / job_id
    destination.mkdir(parents=True, exist_ok=True)
    cancel = threading.Event()

    def notify(value):
        if progress:
            progress(value)

    # Reuse the existing Smart Media Manager yt-dlp/FFmpeg implementation.
    # Audio Only selects bestaudio and runs FFmpegExtractAudio to MP3.
    download_video(
        {
            "id": job_id,
            "url": url,
            "output": str(destination),
            "mode": "Audio Only",
            "quality": "Best",
            "audio_format": "MP3",
        },
        cancel,
        notify,
    )
    candidates = sorted(
        (p for p in destination.glob("*.mp3") if p.is_file() and p.stat().st_size > 0),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise RuntimeError(
            "yt-dlp completed but no MP3 was produced. Check that FFmpeg is available "
            "in the Smart Media Manager runtime."
        )
    return candidates[0]
