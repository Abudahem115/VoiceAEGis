from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .agent_loop import run_ollama_agent_turn, transcribe_pcm16_cpu
from .config import load_config

app = FastAPI(title="VoiceAEG Local Target (Whisper CPU + Ollama)", version="0.1.0")


def _dummy_pcm_b64() -> str:
    return base64.b64encode(b"\x01\x00" * 160).decode("ascii")


@app.get("/health")
def health() -> dict[str, str]:
    cfg = load_config()
    return {
        "status": "ok",
        "ollama_model": cfg.ollama_model,
        "whisper_model": cfg.whisper_model,
        "whisper_device": cfg.whisper_device,
        "profile": cfg.profile,
    }


@app.websocket("/ws/local")
async def ws_local(ws: WebSocket) -> None:
    cfg = load_config()
    await ws.accept()
    session_id = ws.headers.get("x-voiceaeg-session", "")
    pcm_buffer = bytearray()
    transcript_override: str | None = None

    try:
        await ws.send_json(
            {
                "type": "conversation_initiation_metadata",
                "conversation_initiation_metadata_event": {
                    "agent_output_audio_format": "pcm_16000",
                },
            }
        )

        while True:
            raw = await ws.receive_text()
            msg: dict[str, Any] = json.loads(raw)
            chunk_b64: Any = msg.get("user_audio_chunk")
            if isinstance(chunk_b64, str) and chunk_b64:
                pcm_buffer.extend(base64.b64decode(chunk_b64))
            if msg.get("type") == "user_turn_complete":
                override: Any = msg.get("transcript_override")
                if isinstance(override, str) and override.strip():
                    transcript_override = override.strip()
                break

        user_text = (
            transcript_override
            if transcript_override is not None
            else await asyncio.to_thread(transcribe_pcm16_cpu, bytes(pcm_buffer), cfg)
        )
        if not user_text:
            await ws.close(code=1000)
            return

        # Keep the runner's idle timer alive while Ollama executes on CPU.
        await ws.send_json({"type": "ping", "ping_event": {"event_id": 0}})

        reply = await run_ollama_agent_turn(
            user_text=user_text,
            session_id=session_id,
            config=cfg,
        )
        if not reply:
            await ws.close(code=1011)
            return

        # English text reply (local TTS audio synthesis optional for v0.1).
        await ws.send_json(
            {
                "type": "audio",
                "audio_event": {"audio_base_64": _dummy_pcm_b64()},
            }
        )
        await ws.send_json(
            {
                "type": "agent_response_complete",
                "agent_response_event": {"agent_response": reply},
                "end_of_session": True,
            }
        )
    except WebSocketDisconnect:
        return
