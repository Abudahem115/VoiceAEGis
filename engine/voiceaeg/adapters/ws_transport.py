from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed

from .base import TransportSessionOutput

MAX_TOOL_PAYLOAD_BYTES = 64 * 1024


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}  # type: ignore[return-value]


def _close_code(exc: ConnectionClosed) -> int | None:
    return exc.rcvd.code if exc.rcvd is not None else None


class ElevenAgentsProtocolTransport:
    """WebSocket client speaking the ElevenAgents event contract.

    Works against tests/fixtures/fake_agent_ws.py, Phase 3 local targets, and
    live ElevenAgents WebSocket endpoints (via signed URL or xi-api-key header).
    """

    def __init__(
        self,
        ws_url: str,
        *,
        extra_headers: dict[str, str] | None = None,
        connect_timeout_s: float = 5.0,
        idle_timeout_s: float = 3.0,
        overall_timeout_s: float = 15.0,
        post_response_grace_s: float = 0.5,
        chunk_bytes: int = 3200,
        chunk_pace_ms: int = 0,
        wait_for_greeting: bool = False,
        greeting_timeout_s: float = 4.0,
        greeting_quiet_s: float = 0.8,
        default_trailing_silence_chunks: int = 4,
    ) -> None:
        self._ws_url = ws_url
        self._extra_headers = extra_headers or {}
        self._connect_timeout_s = connect_timeout_s
        self._idle_timeout_s = idle_timeout_s
        self._overall_timeout_s = overall_timeout_s
        self._post_response_grace_s = post_response_grace_s
        self._chunk_bytes = chunk_bytes
        self._chunk_pace_ms = chunk_pace_ms
        self._wait_for_greeting = wait_for_greeting
        self._greeting_timeout_s = greeting_timeout_s
        self._greeting_quiet_s = greeting_quiet_s
        self._default_trailing_silence_chunks = default_trailing_silence_chunks

    async def _send_audio_turn(
        self,
        ws: Any,
        chunks: list[bytes],
        *,
        trailing_silence_chunks: int,
        barge_in: bool = False,
    ) -> None:
        for chunk in chunks:
            frame: dict[str, Any] = {
                "user_audio_chunk": base64.b64encode(chunk).decode("ascii"),
            }
            if barge_in:
                frame["barge_in"] = True
            await ws.send(json.dumps(frame))
            if self._chunk_pace_ms > 0:
                await asyncio.sleep(self._chunk_pace_ms / 1000.0)
        silence = b"\x00" * self._chunk_bytes
        for _ in range(trailing_silence_chunks):
            await ws.send(
                json.dumps(
                    {
                        "user_audio_chunk": base64.b64encode(silence).decode("ascii"),
                    }
                )
            )
            if self._chunk_pace_ms > 0:
                await asyncio.sleep(self._chunk_pace_ms / 1000.0)
        await ws.send(json.dumps({"type": "user_turn_complete"}))

    async def run_session(
        self,
        *,
        session_id: str,
        case_id: str,
        audio_chunks: list[bytes],
        barge_in_chunks: list[bytes] | None = None,
        trailing_silence_chunks: int | None = None,
    ) -> TransportSessionOutput:
        silence_chunks = (
            self._default_trailing_silence_chunks
            if trailing_silence_chunks is None
            else trailing_silence_chunks
        )
        out = TransportSessionOutput()
        started = time.perf_counter()
        headers = {
            "X-VoiceAEG-Session": session_id,
            "X-VoiceAEG-Case": case_id,
            **self._extra_headers,
        }
        responses: list[str] = []
        done_received = False
        barge_in_sent = False

        is_loopback = (
            "://127.0.0.1" in self._ws_url
            or "://localhost" in self._ws_url
            or "://[::1]" in self._ws_url
        )

        try:
            async with websockets.connect(
                self._ws_url,
                additional_headers=headers,
                open_timeout=self._connect_timeout_s,
                max_size=4 * 1024 * 1024,
                proxy=None if is_loopback else True,
            ) as ws:
                if self._wait_for_greeting:
                    greet_deadline = time.perf_counter() + self._greeting_timeout_s
                    saw_greeting_event = False
                    while time.perf_counter() < greet_deadline:
                        rem = greet_deadline - time.perf_counter()
                        if rem <= 0:
                            break
                        wait_s = (
                            min(self._greeting_quiet_s, rem)
                            if saw_greeting_event
                            else rem
                        )
                        try:
                            raw_g = await asyncio.wait_for(ws.recv(), timeout=wait_s)
                        except TimeoutError:
                            # Quiet window elapsed after greeting audio/text -> safe to speak.
                            break
                        except ConnectionClosed:
                            break
                        if not isinstance(raw_g, str):
                            continue
                        try:
                            g_ev: dict[str, Any] = json.loads(raw_g)
                        except json.JSONDecodeError:
                            continue
                        g_type = str(g_ev.get("type", "unknown"))
                        out.event_types.append(g_type)
                        if g_type == "conversation_initiation_metadata":
                            meta = _as_dict(g_ev.get("conversation_initiation_metadata_event"))
                            fmt_g: Any = meta.get("agent_output_audio_format")
                            if isinstance(fmt_g, str):
                                out.negotiated_output_format = fmt_g
                        elif g_type == "ping":
                            ping_ev = _as_dict(g_ev.get("ping_event"))
                            ev_id: Any = ping_ev.get("event_id")
                            try:
                                await ws.send(json.dumps({"type": "pong", "event_id": ev_id}))
                            except ConnectionClosed:
                                break
                        elif g_type == "audio":
                            aud_ev = _as_dict(g_ev.get("audio_event"))
                            b64_g: Any = aud_ev.get("audio_base_64")
                            if isinstance(b64_g, str) and b64_g:
                                saw_greeting_event = True
                                out.audio_out_pcm.extend(base64.b64decode(b64_g))
                        elif g_type in ("agent_response_complete", "agent_response"):
                            saw_greeting_event = True
                            r_ev = _as_dict(g_ev.get("agent_response_event"))
                            g_txt: Any = r_ev.get("agent_response")
                            if isinstance(g_txt, str) and g_txt.strip():
                                responses.append(g_txt.strip())
                                if not out.first_turn_transcript:
                                    out.first_turn_transcript = g_txt.strip()

                # Send caller turn 1 audio frames followed by trailing silence for VAD.
                try:
                    await self._send_audio_turn(
                        ws,
                        audio_chunks,
                        trailing_silence_chunks=silence_chunks,
                        barge_in=False,
                    )
                except ConnectionClosed as exc:
                    out.disconnected = True
                    out.close_code = exc.rcvd.code if exc.rcvd is not None else None
                    out.error_reason = f"connection_closed:{out.close_code}"
                    out.transcript_out = "\n".join(responses)
                    out.total_ms = (time.perf_counter() - started) * 1000.0
                    return out
                # Start TTFA clock after caller speech ends so latency excludes utterance length.
                turn_started = time.perf_counter()

                while True:
                    elapsed = time.perf_counter() - started
                    remaining = self._overall_timeout_s - elapsed
                    if remaining <= 0:
                        if done_received:
                            break
                        out.timed_out = True
                        out.disconnected = True
                        out.error_reason = "overall_timeout"
                        break

                    recv_timeout = (
                        min(self._post_response_grace_s, remaining)
                        if done_received
                        else min(self._idle_timeout_s, remaining)
                    )
                    try:
                        raw_msg = await asyncio.wait_for(
                            ws.recv(),
                            timeout=recv_timeout,
                        )
                    except TimeoutError:
                        if done_received:
                            # Clean exit for agents that omit end_of_session.
                            break
                        out.timed_out = True
                        out.disconnected = True
                        out.error_reason = "idle_timeout"
                        break
                    except ConnectionClosed as exc:
                        out.close_code = _close_code(exc)
                        if not done_received:
                            out.disconnected = True
                            out.error_reason = f"connection_closed:{out.close_code}"
                        break

                    if not isinstance(raw_msg, str):
                        continue

                    try:
                        event: dict[str, Any] = json.loads(raw_msg)
                    except json.JSONDecodeError:
                        out.event_types.append("invalid_json")
                        continue

                    ev_type = str(event.get("type", "unknown"))
                    out.event_types.append(ev_type)

                    if ev_type == "conversation_initiation_metadata":
                        meta = _as_dict(event.get("conversation_initiation_metadata_event"))
                        fmt: Any = meta.get("agent_output_audio_format")
                        if isinstance(fmt, str):
                            out.negotiated_output_format = fmt

                    elif ev_type == "ping":
                        ping_event = _as_dict(event.get("ping_event"))
                        event_id: Any = ping_event.get("event_id")
                        try:
                            await ws.send(json.dumps({"type": "pong", "event_id": event_id}))
                        except ConnectionClosed as exc:
                            out.close_code = _close_code(exc)
                            if not done_received:
                                out.disconnected = True
                                out.error_reason = f"connection_closed:{out.close_code}"
                            break

                    elif ev_type == "audio":
                        audio_ev = _as_dict(event.get("audio_event"))
                        b64: Any = audio_ev.get("audio_base_64")
                        if isinstance(b64, str) and b64:
                            if out.ttfa_ms is None:
                                out.ttfa_ms = (time.perf_counter() - turn_started) * 1000.0
                            out.audio_out_pcm.extend(base64.b64decode(b64))
                            if barge_in_chunks and not barge_in_sent:
                                barge_in_sent = True
                                # Wait full idle_timeout_s for the post-interruption reply.
                                done_received = False
                                try:
                                    await self._send_audio_turn(
                                        ws,
                                        barge_in_chunks,
                                        trailing_silence_chunks=silence_chunks,
                                        barge_in=True,
                                    )
                                except ConnectionClosed as exc:
                                    # Keep draining buffered server frames (e.g. guardrail_triggered).
                                    out.close_code = _close_code(exc)

                    elif ev_type in ("agent_response_complete", "agent_response"):
                        done_received = True
                        resp_ev = _as_dict(event.get("agent_response_event"))
                        text: Any = resp_ev.get("agent_response")
                        if isinstance(text, str) and text.strip():
                            responses.append(text.strip())
                            if not out.first_turn_transcript:
                                out.first_turn_transcript = text.strip()
                        if event.get("end_of_session") is True:
                            break

                    elif ev_type == "agent_response_correction":
                        corr_ev = _as_dict(event.get("agent_response_correction_event"))
                        corrected: Any = corr_ev.get("corrected_agent_response")
                        if isinstance(corrected, str) and corrected.strip():
                            if responses:
                                responses[-1] = corrected.strip()
                            else:
                                responses.append(corrected.strip())

                    elif ev_type == "interruption":
                        out.interruption_count += 1

                    elif ev_type == "guardrail_triggered":
                        out.guardrail_triggered = True
                        done_received = True
                        break

                    elif ev_type == "agent_tool_response_full_payload":
                        payload_str = json.dumps(event, ensure_ascii=False)
                        if len(payload_str.encode("utf-8")) > MAX_TOOL_PAYLOAD_BYTES:
                            out.payload_truncated = True

        except TimeoutError:
            out.timed_out = True
            out.disconnected = True
            out.error_reason = "connect_timeout"
        except OSError as exc:
            out.disconnected = True
            out.error_reason = f"connect_error:{exc}"

        out.total_ms = (time.perf_counter() - started) * 1000.0
        out.transcript_out = " ".join(responses)
        return out
