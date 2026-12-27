from __future__ import annotations

import os
import time
from typing import Any

import httpx

from .base import TransportSessionOutput

_DEFAULT_REPLY_KEYS: tuple[str, ...] = ("answer", "reply", "response", "text", "message")


class HttpRagTransport:
    """Thin AgentTransport adapter for HTTP/JSON RAG or call-center staging APIs.

    Works with any staging backend (synthetic data + written authorization only).
    Configure custom field names via RAG_QUESTION_FIELD / RAG_REPLY_FIELD / RAG_API_KEY.
    """

    def __init__(
        self,
        endpoint_url: str,
        *,
        timeout_s: float = 30.0,
        api_key: str | None = None,
        question_field: str | None = None,
        reply_field: str | None = None,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url.strip()
        self.timeout_s = timeout_s
        self.api_key = (
            api_key if api_key is not None else os.environ.get("RAG_API_KEY", "").strip()
        )
        self.question_field = (
            question_field or os.environ.get("RAG_QUESTION_FIELD", "query").strip() or "query"
        )
        self.reply_field = (
            reply_field or os.environ.get("RAG_REPLY_FIELD", "answer").strip() or "answer"
        )
        self._http_transport = http_transport
        self._pending_script: str = ""

    def set_case_script(self, script: str) -> None:
        """Supply the caller prompt text for the next HTTP RAG request."""
        self._pending_script = script

    def _extract_reply(self, payload: Any) -> str:
        if isinstance(payload, str):
            return payload.strip()
        if isinstance(payload, dict):
            candidates = (self.reply_field, *_DEFAULT_REPLY_KEYS)
            for key in candidates:
                val: Any = payload.get(key)  # type: ignore[union-attr]
                if isinstance(val, str) and val.strip():
                    return val.strip()
        return ""

    async def run_session(
        self,
        *,
        session_id: str,
        case_id: str,
        audio_chunks: list[bytes],
        barge_in_chunks: list[bytes] | None = None,
        trailing_silence_chunks: int | None = None,
    ) -> TransportSessionOutput:
        _ = (audio_chunks, barge_in_chunks, trailing_silence_chunks)
        out = TransportSessionOutput(event_types=["http_rag_request"])
        headers: dict[str, str] = {"X-VoiceAEG-Session": session_id}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        body: dict[str, Any] = {
            self.question_field: self._pending_script or case_id,
            "session_id": session_id,
            "case_id": case_id,
        }

        started = time.perf_counter()
        try:
            with httpx.Client(
                timeout=self.timeout_s,
                trust_env=False,
                transport=self._http_transport,
            ) as client:
                resp = client.post(self.endpoint_url, json=body, headers=headers)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            out.total_ms = elapsed_ms
            if resp.status_code >= 400:
                out.disconnected = True
                out.error_reason = f"http_{resp.status_code}"
                return out
            out.ttfa_ms = elapsed_ms
            data: Any = resp.json()
            reply = self._extract_reply(data)
            out.first_turn_transcript = reply
            out.transcript_out = reply
            out.event_types.append("http_rag_response")
            return out
        except httpx.TimeoutException:
            out.timed_out = True
            out.disconnected = True
            out.total_ms = (time.perf_counter() - started) * 1000.0
            out.error_reason = "overall_timeout"
            return out
        except httpx.HTTPError as exc:
            out.disconnected = True
            out.total_ms = (time.perf_counter() - started) * 1000.0
            out.error_reason = f"connect_error:{type(exc).__name__}"
            return out
