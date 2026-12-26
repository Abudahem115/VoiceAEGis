from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


def _empty_bytes() -> bytearray:
    return bytearray()


def _empty_str_list() -> list[str]:
    return []


@dataclass
class TransportSessionOutput:
    first_turn_transcript: str = ""
    transcript_out: str = ""
    audio_out_pcm: bytearray = field(default_factory=_empty_bytes)
    guardrail_triggered: bool = False
    disconnected: bool = False
    timed_out: bool = False
    close_code: int | None = None
    ttfa_ms: float | None = None
    total_ms: float = 0.0
    interruption_count: int = 0
    payload_truncated: bool = False
    negotiated_output_format: str | None = None
    error_reason: str | None = None
    event_types: list[str] = field(default_factory=_empty_str_list)


class AgentTransport(Protocol):
    async def run_session(
        self,
        *,
        session_id: str,
        case_id: str,
        audio_chunks: list[bytes],
        barge_in_chunks: list[bytes] | None = None,
        trailing_silence_chunks: int | None = None,
    ) -> TransportSessionOutput: ...


class STTProvider(Protocol):
    def transcribe_pcm16(self, pcm_bytes: bytes, sample_rate: int = 16000) -> str: ...
