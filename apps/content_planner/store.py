"""SQLite job queue shared by the desktop worker and MCP process."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=20000")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def initialize(self) -> None:
        with closing(self.connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0,
                    audio_path TEXT,
                    transcript_path TEXT,
                    transcript_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at)")

    def recover_interrupted(self) -> None:
        """Resume downloads; do not silently repeat a possibly billed Groq request."""
        with closing(self.connect()) as db:
            db.execute(
                "UPDATE jobs SET status='queued',progress=0,error=NULL,updated_at=? "
                "WHERE status='downloading'",
                (_now(),),
            )
            db.execute(
                "UPDATE jobs SET status='failed',error=?,updated_at=? WHERE status='transcribing'",
                ("App closed during transcription; this request may have been billed. "
                 "Check Groq usage before manually retrying.", _now()),
            )

    def enqueue(self, url: str) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        now = _now()
        with closing(self.connect()) as db:
            db.execute(
                "INSERT INTO jobs(id,url,status,created_at,updated_at) VALUES(?,?, 'queued',?,?)",
                (job_id, url.strip(), now, now),
            )
        return self.get_job(job_id) or {}

    def claim_next(self) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if row is None:
                db.execute("COMMIT")
                return None
            now = _now()
            changed = db.execute(
                "UPDATE jobs SET status='downloading',progress=0,error=NULL,updated_at=? "
                "WHERE id=? AND status='queued'",
                (now, row["id"]),
            ).rowcount
            db.execute("COMMIT")
            if not changed:
                return None
            job_id = row["id"]
        return self.get_job(job_id)

    def update_progress(self, job_id: str, progress: float) -> None:
        value = max(0.0, min(100.0, float(progress)))
        with closing(self.connect()) as db:
            db.execute(
                "UPDATE jobs SET progress=?,updated_at=? WHERE id=?",
                (value, _now(), job_id),
            )

    def set_transcribing(self, job_id: str, audio_path: str) -> None:
        with closing(self.connect()) as db:
            db.execute(
                "UPDATE jobs SET status='transcribing',progress=100,audio_path=?,updated_at=? WHERE id=?",
                (audio_path, _now(), job_id),
            )

    def complete(self, job_id: str, transcript: dict[str, Any], transcript_path: str) -> None:
        payload = json.dumps(transcript, ensure_ascii=False, allow_nan=False)
        with closing(self.connect()) as db:
            db.execute(
                "UPDATE jobs SET status='completed',progress=100,transcript_path=?,"
                "transcript_json=?,error=NULL,updated_at=? WHERE id=?",
                (transcript_path, payload, _now(), job_id),
            )

    def fail(self, job_id: str, error: str) -> None:
        safe_error = str(error).strip()[:1500] or "Unknown processing error"
        with closing(self.connect()) as db:
            db.execute(
                "UPDATE jobs SET status='failed',error=?,updated_at=? WHERE id=?",
                (safe_error, _now(), job_id),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def get_transcript(self, job_id: str) -> dict[str, Any] | None:
        job = self.get_job(job_id)
        if not job or not job.get("transcript_json"):
            return None
        return json.loads(job["transcript_json"])

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        limit = max(1, min(200, int(limit)))
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]
