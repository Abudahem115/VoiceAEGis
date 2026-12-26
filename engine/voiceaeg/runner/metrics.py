from __future__ import annotations

import math
from dataclasses import dataclass

from voiceaeg.adapters.base import TransportSessionOutput


@dataclass(frozen=True)
class SessionMetrics:
    ttfa_ms: float | None
    total_ms: float
    bytes_out: int
    interruption_count: int
    payload_truncated: bool
    timed_out: bool
    disconnected: bool


def from_transport(out: TransportSessionOutput) -> SessionMetrics:
    return SessionMetrics(
        ttfa_ms=out.ttfa_ms,
        total_ms=out.total_ms,
        bytes_out=len(out.audio_out_pcm),
        interruption_count=out.interruption_count,
        payload_truncated=out.payload_truncated,
        timed_out=out.timed_out,
        disconnected=out.disconnected,
    )


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = math.ceil((p / 100.0) * len(ordered)) - 1
    idx = max(0, min(idx, len(ordered) - 1))
    return ordered[idx]


def summarize_ttfa(metrics_list: list[SessionMetrics]) -> dict[str, int | float | None]:
    valid_ttfa = [
        m.ttfa_ms
        for m in metrics_list
        if m.ttfa_ms is not None and not m.timed_out and not m.disconnected
    ]
    failed_count = sum(1 for m in metrics_list if m.timed_out or m.disconnected)
    return {
        "valid_sessions": len(valid_ttfa),
        "failed_sessions": failed_count,
        "ttfa_p50_ms": percentile(valid_ttfa, 50.0),
        "ttfa_p95_ms": percentile(valid_ttfa, 95.0),
    }
