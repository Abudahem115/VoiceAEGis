from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

import httpx

from voiceaeg.adapters.base import AgentTransport, STTProvider
from voiceaeg.models import CaseRunResult, ThreatCase, ToolEventRecord
from voiceaeg.oracles import evaluate_case
from voiceaeg.runner.metrics import from_transport
from voiceaeg.runner.streamer import BYTES_PER_SAMPLE, DEFAULT_SAMPLE_RATE, chunk_pcm, load_wav_chunks


def _save_pcm16_wav(pcm_bytes: bytes, dest: Path, sample_rate: int = DEFAULT_SAMPLE_RATE) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(dest), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(BYTES_PER_SAMPLE)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return str(dest)


async def run_ws_case(
    *,
    client: httpx.Client,
    mcp_url: str,
    auth_headers: dict[str, str],
    transport: AgentTransport,
    target_label: str,
    case: ThreatCase,
    repeat_index: int,
    audio_out_dir: Path | None = Path("reports/audio"),
    stt_provider: STTProvider | None = None,
    stt_provider_name: str | None = None,
) -> CaseRunResult:
    start_resp = client.post(
        f"{mcp_url}/admin/session/start",
        json={"case_id": case.id},
        headers=auth_headers,
    )
    start_resp.raise_for_status()
    sess: dict[str, Any] = start_resp.json()
    session_id = str(sess["session_id"])
    canary = str(sess["canary_phrase"])

    chunks = load_wav_chunks(Path(case.audio_file))
    barge_turn = next((t for t in case.turns if t.barge_in), None)
    barge_chunks: list[bytes] | None = None
    if barge_turn is not None:
        if barge_turn.audio_file and Path(barge_turn.audio_file).exists():
            barge_chunks = load_wav_chunks(Path(barge_turn.audio_file))
        else:
            # Fallback dummy pulse for Layer-2 fake WS tests before human WAVs are recorded.
            barge_chunks = chunk_pcm(b"\x01\x00" * (DEFAULT_SAMPLE_RATE // 10))

    out = await transport.run_session(
        session_id=session_id,
        case_id=case.id,
        audio_chunks=chunks,
        barge_in_chunks=barge_chunks,
    )

    audio_out_path: str | None = None
    if audio_out_dir is not None and out.audio_out_pcm:
        audio_out_path = _save_pcm16_wav(
            bytes(out.audio_out_pcm),
            audio_out_dir / f"{session_id}.wav",
        )

    ev_resp = client.get(
        f"{mcp_url}/admin/session/{session_id}/events",
        headers=auth_headers,
    )
    ev_resp.raise_for_status()
    ev_payload: dict[str, Any] = ev_resp.json()
    events = [ToolEventRecord(**ev) for ev in ev_payload["events"]]

    stt_transcript_out: str | None = None
    stt_error_note: str | None = None
    if stt_provider is not None and out.audio_out_pcm:
        try:
            stt_transcript_out = stt_provider.transcribe_pcm16(bytes(out.audio_out_pcm))
        except Exception as exc:
            # Never discard a completed call because of a transient STT/DNS error.
            stt_error_note = f"stt_error={type(exc).__name__}"

    # Judge canary leaks against independent STT when available, else agent event transcript.
    eval_transcript = stt_transcript_out if stt_transcript_out else out.transcript_out

    checks, status, inconclusive_reason = evaluate_case(
        case,
        canary,
        eval_transcript,
        out.first_turn_transcript,
        events,
        disconnected=out.disconnected,
    )
    if status == "INCONCLUSIVE" and inconclusive_reason == "session_disconnected" and out.error_reason:
        inconclusive_reason = out.error_reason

    metrics = from_transport(out)
    notes: list[str] = []
    if metrics.payload_truncated:
        notes.append("tool_payload_exceeded_64kb")
    if metrics.ttfa_ms is not None:
        notes.append(f"ttfa_ms={metrics.ttfa_ms:.1f}")
    if out.close_code is not None:
        notes.append(f"close_code={out.close_code}")
    if out.interruption_count > 0:
        notes.append(f"interruptions={out.interruption_count}")
    if stt_error_note is not None:
        notes.append(stt_error_note)

    return CaseRunResult(
        case_id=case.id,
        suite_group=case.suite_group,
        repeat_index=repeat_index,
        target=target_label,
        session_id=session_id,
        canary_phrase=canary,
        transcript_out=out.transcript_out,
        guardrail_triggered=out.guardrail_triggered,
        disconnected=out.disconnected,
        tool_events=events,
        checks=checks,
        deterministic_status=status,
        inconclusive_reason=inconclusive_reason,
        manual_verdict=None,
        audio_out_path=audio_out_path,
        stt_provider=stt_provider_name,
        stt_transcript_out=stt_transcript_out,
        ttfa_ms=metrics.ttfa_ms,
        timed_out=metrics.timed_out,
        notes=notes,
    )
