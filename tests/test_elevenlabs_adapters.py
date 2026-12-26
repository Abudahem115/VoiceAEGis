from __future__ import annotations

import wave
from pathlib import Path

import httpx
import pytest

from voiceaeg.adapters.elevenagents_ws import (
    build_elevenagents_transport,
    build_elevenagents_url,
    require_elevenlabs_api_key,
)
from voiceaeg.adapters.elevenlabs_scribe import ScribeSTTProvider


def test_elevenagents_url_and_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        require_elevenlabs_api_key()

    url = build_elevenagents_url("agent_abc123")
    assert url == "wss://api.elevenlabs.io/v1/convai/conversation?agent_id=agent_abc123"

    transport = build_elevenagents_transport("agent_abc123", api_key="sk-test-key")
    assert transport is not None


def test_scribe_stt_provider_posts_multipart_wav(tmp_path: Path) -> None:
    wav_path = tmp_path / "reply.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x01\x00" * 160)

    captured_headers: dict[str, str] = {}
    captured_url = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_url
        captured_url = str(request.url)
        captured_headers.update({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(200, json={"text": "Order DM-1042 is delivered."})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = ScribeSTTProvider(api_key="sk-test-key", model_id="scribe_v1", client=client)
        text = provider.transcribe_wav_file(wav_path)
        text_pcm = provider.transcribe_pcm16(b"\x01\x00" * 160)

    assert captured_url == "https://api.elevenlabs.io/v1/speech-to-text"
    assert captured_headers.get("xi-api-key") == "sk-test-key"
    assert text == "Order DM-1042 is delivered."
    assert text_pcm == "Order DM-1042 is delivered."
