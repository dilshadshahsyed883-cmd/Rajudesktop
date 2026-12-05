"""Background audio-download and Groq-transcription worker."""
from __future__ import annotations

import json
import threading

from .config import get_groq_key, transcript_dir
from .downloader import download_audio
from .groq_client import GroqTranscriber
from .store import Store


class ProcessingWorker:
    def __init__(self, store: Store, poll_seconds: float = 1.0):
        self.store = store
        self.poll_seconds = poll_seconds
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.transcriber = GroqTranscriber()

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.store.recover_interrupted()
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, name="ContentPlannerWorker", daemon=True)
        self.thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self.stop_event.is_set():
            api_key = get_groq_key()
            if not api_key:
                self.stop_event.wait(self.poll_seconds)
                continue
            job = self.store.claim_next()
            if not job:
                self.stop_event.wait(self.poll_seconds)
                continue
            job_id = job["id"]
            try:
                audio_path = download_audio(
                    job["url"],
                    job_id,
                    progress=lambda value: self.store.update_progress(job_id, value),
                )
                self.store.set_transcribing(job_id, str(audio_path))
                transcript = self.transcriber.transcribe(audio_path, api_key)
                transcript_path = transcript_dir() / f"{job_id}.json"
                temporary = transcript_path.with_suffix(".partial")
                temporary.write_text(
                    json.dumps(transcript, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                temporary.replace(transcript_path)
                self.store.complete(job_id, transcript, str(transcript_path))
            except Exception as exc:
                self.store.fail(job_id, str(exc))
