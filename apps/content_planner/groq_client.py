"""Groq transcription adapter based on voice_clone/edge_tts/groq_byok.py."""
from __future__ import annotations

from pathlib import Path
import httpx

BASE_URL = "https://api.groq.com/openai/v1"
MODEL = "whisper-large-v3-turbo"
MAX_UPLOAD_BYTES = 24_000_000


class GroqTranscriber:
    def verify_key(self, api_key: str) -> None:
        if not api_key.startswith("gsk_") or len(api_key) < 24:
            raise ValueError("Enter a valid Groq API key.")
        try:
            with httpx.Client(timeout=httpx.Timeout(15, connect=10), trust_env=False,
                              follow_redirects=False) as client:
                response = client.get(
                    f"{BASE_URL}/models/{MODEL}",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
        except httpx.HTTPError as exc:
            raise RuntimeError("Could not verify the Groq API key. Check your connection.") from exc
        if response.status_code in (401, 403, 404):
            raise ValueError("Groq rejected the key or the transcription model is unavailable.")
        if response.status_code != 200:
            raise RuntimeError(f"Groq key verification failed (HTTP {response.status_code}).")

    def transcribe(self, audio_path: str | Path, api_key: str) -> dict:
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found: {path}")
        if path.stat().st_size > MAX_UPLOAD_BYTES:
            raise ValueError(
                "Audio exceeds the 24 MB upload limit. Split/ compress long audio before retrying."
            )
        if path.stat().st_size == 0:
            raise ValueError("Audio file is empty.")
        headers = {"Authorization": f"Bearer {api_key}"}
        timeout = httpx.Timeout(180, connect=15)
        try:
            with httpx.Client(timeout=timeout, trust_env=False,
                              follow_redirects=False) as client, path.open("rb") as audio:
                response = client.post(
                    f"{BASE_URL}/audio/transcriptions",
                    headers=headers,
                    files=[
                        ("file", (path.name, audio, "audio/mpeg")),
                        ("model", (None, MODEL)),
                        ("response_format", (None, "verbose_json")),
                        ("timestamp_granularities[]", (None, "word")),
                        ("timestamp_granularities[]", (None, "segment")),
                    ],
                )
        except httpx.HTTPError as exc:
            raise RuntimeError("Groq transcription request failed. Check network and retry.") from exc
        if response.status_code != 200:
            # Do not include response body: upstream errors can contain sensitive details.
            raise RuntimeError(f"Groq transcription failed (HTTP {response.status_code}).")
        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeError("Groq returned an invalid JSON transcript.") from exc
        if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
            raise RuntimeError("Groq response did not include timestamped transcript segments.")
        data.setdefault("words", [])
        if not isinstance(data["words"], list):
            raise RuntimeError("Groq returned an invalid word timestamp list.")
        return data
