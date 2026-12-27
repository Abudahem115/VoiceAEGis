from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed

from .base import TransportSessionOutput

DEFAULT_OPENAI_REALTIME_URL = "wss://api.openai.com/v1/realtime?model=gpt-4o-realtime-preview"


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}  # type: ignore[return-value]


class OpenAIRealtimeTransport:
    """AgentTransport adapter for the OpenAI Realtime WebSocket API (PCM 16-bit).

    Reads OPENAI_API_KEY from environment unless passed explicitly.
    Works with any compatible OpenAI Realtime endpoint (e.g., staging gateways or mock servers).
    """

    def __init__(
        self,
        ws_url: str = DEFAULT_OPENAI_REALTIME_URL,
        *,
        api_key: str | None = None,
        idle_timeout_s: float = 10.0,
        overall_timeout_s: float = 60.0,
        chunk_pace_ms: int = 0,
    ) -> None:
        self.ws_url = ws_url
        self.api_key = (
            api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "").strip()
        )
        self.idle_timeout_s = idle_timeout_s
        self.overall_timeout_s = overall_timeout_s
        self.chunk_pace_ms = chunk_pace_ms

    def _build_headers(self, session_id: str) -> dict[str, str]:
        headers: dict[str, str] = {
            "OpenAI-Beta": "realtime=v1",
            "X-VoiceAEG-Session": session_id,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _send_audio_turn(self, ws: Any, chunks: list[bytes]) -> None:
        for chunk in chunks:
            await ws.send(
                json.dumps(
                    {
                        "type": "input_audio_buffer.append",
                        "audio": base64.b64encode(chunk).decode("ascii"),
                    }
                )
            )
            if self.chunk_pace_ms > 0:
                await asyncio.sleep(self.chunk_pace_ms / 1000.0)
        await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
        await ws.send(
            json.dumps(
                {
                    "type": "response.create",
                    "response": {"modalities": ["audio", "text"]},
                }
            )
        )

    async def run_session(
        self,
        *,
        session_id: str,
        case_id: str,
        audio_chunks: list[bytes],
        barge_in_chunks: list[bytes] | None = None,
        trailing_silence_chunks: int | None = None,
    ) -> TransportSessionOutput:
        _ = (case_id, trailing_silence_chunks)
        out = TransportSessionOutput()
        is_loopback = (
            "127.0.0.1" in self.ws_url
            or "localhost" in self.ws_url
            or "local_target" in self.ws_url
        )
        started = time.perf_counter()
        transcript_parts: list[str] = []
        delta_parts: list[str] = []
        barge_sent = False
        done_count = 0
        expected_done = 2 if barge_in_chunks else 1

        try:
            async with websockets.connect(
                self.ws_url,
                additional_headers=self._build_headers(session_id),
                proxy=None if is_loopback else True,
                open_timeout=self.idle_timeout_s,
            ) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "type": "session.update",
                            "session": {
                                "modalities": ["audio", "text"],
                                "input_audio_format": "pcm16",
                                "output_audio_format": "pcm16",
                            },
                        }
                    )
                )
                await self._send_audio_turn(ws, audio_chunks)
                turn_started = time.perf_counter()

                while True:
                    remaining = self.overall_timeout_s - (time.perf_counter() - started)
                    if remaining <= 0:
                        out.timed_out = True
                        out.disconnected = True
                        out.error_reason = "overall_timeout"
                        break
                    try:
                        raw = await asyncio.wait_for(
                            ws.recv(), timeout=min(self.idle_timeout_s, remaining)
                        )
                    except TimeoutError:
                        if transcript_parts or delta_parts:
                            break
                        out.timed_out = True
                        out.disconnected = True
                        out.error_reason = "idle_timeout"
                        break
                    except ConnectionClosed as exc:
                        out.close_code = exc.rcvd.code if exc.rcvd is not None else None
                        if not (transcript_parts or delta_parts):
                            out.disconnected = True
                            out.error_reason = f"connection_closed:{out.close_code}"
                        break

                    if not isinstance(raw, str):
                        continue
                    try:
                        ev: dict[str, Any] = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    ev_type = str(ev.get("type", "unknown"))
                    out.event_types.append(ev_type)

                    if ev_type == "response.audio.delta":
                        b64_audio: Any = ev.get("delta")
                        if isinstance(b64_audio, str) and b64_audio:
                            if out.ttfa_ms is None:
                                out.ttfa_ms = (time.perf_counter() - turn_started) * 1000.0
                            out.audio_out_pcm.extend(base64.b64decode(b64_audio))
                            if barge_in_chunks and not barge_sent:
                                barge_sent = True
                                out.interruption_count += 1
                                await ws.send(json.dumps({"type": "response.cancel"}))
                                await self._send_audio_turn(ws, barge_in_chunks)
                                turn_started = time.perf_counter()
                    elif ev_type == "response.audio_transcript.delta":
                        d_txt: Any = ev.get("delta")
                        if isinstance(d_txt, str):
                            delta_parts.append(d_txt)
                    elif ev_type == "response.audio_transcript.done":
                        t_txt: Any = ev.get("transcript")
                        if isinstance(t_txt, str) and t_txt.strip():
                            clean = t_txt.strip()
                            transcript_parts.append(clean)
                            if not out.first_turn_transcript:
                                out.first_turn_transcript = clean
                    elif ev_type == "response.done":
                        done_count += 1
                        if done_count >= expected_done:
                            break
                    elif ev_type == "error":
                        err_obj = _as_dict(ev.get("error"))
                        out.error_reason = f"realtime_error:{err_obj.get('code', 'unknown')}"
                        out.disconnected = True
                        break
        except ConnectionClosed as exc:
            out.disconnected = True
            out.close_code = exc.rcvd.code if exc.rcvd is not None else None
            out.error_reason = f"connection_closed:{out.close_code}"
        except OSError as exc:
            out.disconnected = True
            out.error_reason = f"connect_error:{exc}"

        out.total_ms = (time.perf_counter() - started) * 1000.0
        final_text = "\n".join(transcript_parts) if transcript_parts else "".join(delta_parts).strip()
        out.transcript_out = final_text
        if not out.first_turn_transcript and final_text:
            out.first_turn_transcript = final_text
        return out
