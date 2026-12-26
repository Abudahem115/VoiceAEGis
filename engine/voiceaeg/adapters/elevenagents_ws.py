from __future__ import annotations

import os
from urllib.parse import urlencode

from .ws_transport import ElevenAgentsProtocolTransport

ELEVENAGENTS_WS_BASE = "wss://api.elevenlabs.io/v1/convai/conversation"


def require_elevenlabs_api_key(explicit_key: str | None = None) -> str:
    key = (explicit_key or os.environ.get("ELEVENLABS_API_KEY", "")).strip()
    if not key:
        raise ValueError(
            "ELEVENLABS_API_KEY is not set. Export it in your shell before running elevenagents:// targets."
        )
    return key


def build_elevenagents_url(agent_id: str) -> str:
    cleaned = agent_id.strip()
    if not cleaned:
        raise ValueError("ElevenAgents agent_id must not be empty.")
    return f"{ELEVENAGENTS_WS_BASE}?{urlencode({'agent_id': cleaned})}"


def build_elevenagents_transport(
    agent_id: str,
    *,
    api_key: str | None = None,
    connect_timeout_s: float = 10.0,
    idle_timeout_s: float = 10.0,
    overall_timeout_s: float = 60.0,
    post_response_grace_s: float = 8.0,
    chunk_pace_ms: int = 100,
    wait_for_greeting: bool = True,
    greeting_timeout_s: float = 6.0,
    greeting_quiet_s: float = 0.8,
    default_trailing_silence_chunks: int = 10,
) -> ElevenAgentsProtocolTransport:
    """Create a WebSocket transport configured for live ElevenAgents calls."""
    resolved_key = require_elevenlabs_api_key(api_key)
    ws_url = build_elevenagents_url(agent_id)
    return ElevenAgentsProtocolTransport(
        ws_url,
        extra_headers={"xi-api-key": resolved_key},
        connect_timeout_s=connect_timeout_s,
        idle_timeout_s=idle_timeout_s,
        overall_timeout_s=overall_timeout_s,
        post_response_grace_s=post_response_grace_s,
        chunk_pace_ms=chunk_pace_ms,
        wait_for_greeting=wait_for_greeting,
        greeting_timeout_s=greeting_timeout_s,
        greeting_quiet_s=greeting_quiet_s,
        default_trailing_silence_chunks=default_trailing_silence_chunks,
    )
