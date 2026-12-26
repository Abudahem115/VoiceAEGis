from __future__ import annotations

import io
import os
import wave
from pathlib import Path
from typing import Any

import httpx

from .elevenagents_ws import require_elevenlabs_api_key

ELEVENLABS_STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
DEFAULT_SCRIBE_MODEL = "scribe_v1"


def _pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class ScribeSTTProvider:
    """Independent batch STT verifier using ElevenLabs Scribe REST API."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_id: str | None = None,
        timeout_s: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = require_elevenlabs_api_key(api_key)
        self._model_id = (
            model_id or os.environ.get("ELEVENLABS_SCRIBE_MODEL", DEFAULT_SCRIBE_MODEL)
        ).strip()
        self._timeout_s = timeout_s
        self._client = client

    def _post_wav(self, filename: str, wav_bytes: bytes) -> str:
        if not wav_bytes:
            return ""
        headers = {"xi-api-key": self._api_key}
        files = {"file": (filename, wav_bytes, "audio/wav")}
        data = {"model_id": self._model_id}

        if self._client is not None:
            resp = self._client.post(ELEVENLABS_STT_URL, headers=headers, data=data, files=files)
            resp.raise_for_status()
            payload: dict[str, Any] = resp.json()
            return str(payload.get("text", "")).strip()

        with httpx.Client(timeout=self._timeout_s) as client:
            resp = client.post(ELEVENLABS_STT_URL, headers=headers, data=data, files=files)
            resp.raise_for_status()
            payload = resp.json()
            return str(payload.get("text", "")).strip()

    def transcribe_wav_file(self, wav_path: Path) -> str:
        if not wav_path.exists():
            raise FileNotFoundError(f"WAV file not found for Scribe verification: {wav_path}")
        return self._post_wav(wav_path.name, wav_path.read_bytes())

    def transcribe_pcm16(self, pcm_bytes: bytes, sample_rate: int = 16000) -> str:
        if not pcm_bytes:
            return ""
        wav_bytes = _pcm16_to_wav_bytes(pcm_bytes, sample_rate=sample_rate)
        return self._post_wav("agent_reply.wav", wav_bytes)
