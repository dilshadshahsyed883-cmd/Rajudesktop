"""Shared paths and secure credential access for Content Planner."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "ContentPlanner"
KEYRING_SERVICE = "ContentPlanner"
GROQ_KEY_NAME = "groq_api_key"


def app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        root = Path(base)
    else:
        root = Path.home() / ".local" / "share"
    path = root / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return app_data_dir() / "content_planner.db"


def audio_dir() -> Path:
    path = app_data_dir() / "audio"
    path.mkdir(parents=True, exist_ok=True)
    return path


def transcript_dir() -> Path:
    path = app_data_dir() / "transcripts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_groq_key() -> str | None:
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, GROQ_KEY_NAME)
    except Exception:
        return None


def save_groq_key(api_key: str) -> None:
    import keyring
    keyring.set_password(KEYRING_SERVICE, GROQ_KEY_NAME, api_key.strip())


def clear_groq_key() -> None:
    import keyring
    try:
        keyring.delete_password(KEYRING_SERVICE, GROQ_KEY_NAME)
    except keyring.errors.PasswordDeleteError:
        pass
