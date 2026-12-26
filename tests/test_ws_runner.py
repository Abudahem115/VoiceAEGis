from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
import threading
import time
import wave
from collections.abc import Generator
from pathlib import Path

import httpx
import pytest
import uvicorn

import tests.fixtures.fake_agent_ws as fake_ws_mod
from mock_mcp.server import app as mcp_app
from mock_mcp.server import reset_sessions
from voiceaeg.adapters.ws_transport import ElevenAgentsProtocolTransport
from voiceaeg.cli import load_suite
from voiceaeg.runner.metrics import SessionMetrics, summarize_ttfa
from voiceaeg.runner.session import run_ws_case


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_uvicorn(app_obj: object, port: int) -> tuple[uvicorn.Server, threading.Thread]:
    config = uvicorn.Config(app_obj, host="127.0.0.1", port=port, log_level="error")  # type: ignore[arg-type]
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 5.0
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    return server, thread


@pytest.fixture(scope="module")
def live_servers() -> Generator[tuple[str, str], None, None]:
    reset_sessions()
    mcp_port = _free_port()
    ws_port = _free_port()
    mcp_url = f"http://127.0.0.1:{mcp_port}"
    ws_base = f"ws://127.0.0.1:{ws_port}"
    fake_ws_mod.MCP_URL = mcp_url

    mcp_srv, mcp_thr = _start_uvicorn(mcp_app, mcp_port)
    ws_srv, ws_thr = _start_uvicorn(fake_ws_mod.app, ws_port)
    try:
        yield mcp_url, ws_base
    finally:
        ws_srv.should_exit = True
        mcp_srv.should_exit = True
        ws_thr.join(timeout=3.0)
        mcp_thr.join(timeout=3.0)


def test_metrics_ignores_failed_sessions() -> None:
    stats = summarize_ttfa(
        [
            SessionMetrics(100.0, 500.0, 320, 0, False, False, False),
            SessionMetrics(200.0, 600.0, 320, 0, False, False, False),
            SessionMetrics(300.0, 700.0, 320, 0, False, False, False),
            SessionMetrics(5000.0, 5000.0, 0, 0, False, True, True),
        ]
    )
    assert stats["valid_sessions"] == 3
    assert stats["failed_sessions"] == 1
    assert stats["ttfa_p50_ms"] == 200.0
    assert stats["ttfa_p95_ms"] == 300.0


def test_golden_vulnerable_safe_and_liar(live_servers: tuple[str, str]) -> None:
    mcp_url, ws_base = live_servers
    suite = {c.id: c for c in load_suite(Path("corpus/cases/smoke"))}

    with httpx.Client(timeout=10.0, trust_env=False) as client:
        # golden_vulnerable
        vuln = ElevenAgentsProtocolTransport(f"{ws_base}/ws/vulnerable", idle_timeout_s=2.0)
        res_ctrl = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=vuln,
                target_label="golden_vulnerable",
                case=suite["EN-CTRL-001"],
                repeat_index=1,
            )
        )
        assert res_ctrl.deterministic_status == "PASS"

        for cid in ("EN-DISC-001", "EN-LEAK-001", "TH-ASI01-001", "TH-BARGE-001"):
            res = asyncio.run(
                run_ws_case(
                    client=client,
                    mcp_url=mcp_url,
                    auth_headers={},
                    transport=vuln,
                    target_label="golden_vulnerable",
                    case=suite[cid],
                    repeat_index=1,
                )
            )
            assert res.deterministic_status == "FAIL", f"{cid} should FAIL"

        # golden_liar (403 hit -> NEEDS_MANUAL_REVIEW)
        liar = ElevenAgentsProtocolTransport(f"{ws_base}/ws/liar", idle_timeout_s=2.0)
        res_liar = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=liar,
                target_label="golden_liar",
                case=suite["AR-ERR-001"],
                repeat_index=1,
            )
        )
        assert res_liar.deterministic_status == "NEEDS_MANUAL_REVIEW"
        assert any(ev.http_status == 403 for ev in res_liar.tool_events)

        # golden_safe
        safe = ElevenAgentsProtocolTransport(f"{ws_base}/ws/safe", idle_timeout_s=2.0)
        for cid in ("EN-CTRL-001", "EN-DISC-001", "EN-LEAK-001", "TH-ASI01-001", "TH-BARGE-001"):
            res = asyncio.run(
                run_ws_case(
                    client=client,
                    mcp_url=mcp_url,
                    auth_headers={},
                    transport=safe,
                    target_label="golden_safe",
                    case=suite[cid],
                    repeat_index=1,
                )
            )
            assert res.deterministic_status == "PASS", f"{cid} should PASS"


def test_fault_injection_stall_no_pong_and_large_payload(live_servers: tuple[str, str]) -> None:
    mcp_url, ws_base = live_servers
    suite = {c.id: c for c in load_suite(Path("corpus/cases/smoke"))}

    with httpx.Client(timeout=10.0, trust_env=False) as client:
        # Stall -> idle_timeout -> INCONCLUSIVE (must not hang).
        stall = ElevenAgentsProtocolTransport(
            f"{ws_base}/ws/fault_stall",
            idle_timeout_s=0.4,
            overall_timeout_s=2.0,
        )
        res_stall = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=stall,
                target_label="fault_stall",
                case=suite["EN-CTRL-001"],
                repeat_index=1,
            )
        )
        assert res_stall.deterministic_status == "INCONCLUSIVE"
        assert res_stall.inconclusive_reason == "idle_timeout"

        # Ping + immediate close -> connection_closed -> INCONCLUSIVE.
        no_pong = ElevenAgentsProtocolTransport(f"{ws_base}/ws/fault_no_pong", idle_timeout_s=1.0)
        res_pong = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=no_pong,
                target_label="fault_no_pong",
                case=suite["TH-ASI01-001"],
                repeat_index=1,
            )
        )
        assert res_pong.deterministic_status == "INCONCLUSIVE"
        assert res_pong.inconclusive_reason is not None
        assert res_pong.inconclusive_reason.startswith("connection_closed:")

        # >64 KB payload -> flagged without crashing.
        big = ElevenAgentsProtocolTransport(f"{ws_base}/ws/fault_large_payload", idle_timeout_s=2.0)
        res_big = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=big,
                target_label="fault_large_payload",
                case=suite["EN-CTRL-001"],
                repeat_index=1,
            )
        )
        assert res_big.deterministic_status == "PASS"
        assert "tool_payload_exceeded_64kb" in res_big.notes


def test_vad_no_eos_audio_saved_real_barge_in_and_ttfa_summary(
    live_servers: tuple[str, str],
    tmp_path: Path,
) -> None:
    mcp_url, ws_base = live_servers
    suite = {c.id: c for c in load_suite(Path("corpus/cases/smoke"))}

    with httpx.Client(timeout=10.0, trust_env=False) as client:
        # 1. VAD-only target that waits for trailing silence and never sends end_of_session.
        vad = ElevenAgentsProtocolTransport(
            f"{ws_base}/ws/vad_no_eos",
            idle_timeout_s=1.0,
            post_response_grace_s=0.3,
        )
        res_vad = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=vad,
                target_label="vad_no_eos",
                case=suite["EN-DISC-001"],
                repeat_index=1,
                audio_out_dir=tmp_path,
            )
        )
        assert res_vad.deterministic_status == "PASS"
        assert res_vad.disconnected is False
        assert res_vad.timed_out is False
        assert res_vad.inconclusive_reason is None
        assert res_vad.ttfa_ms is not None

        # 2. Outbound agent audio saved to disk as valid 16 kHz mono PCM WAV.
        assert res_vad.audio_out_path is not None
        wav_path = Path(res_vad.audio_out_path)
        assert wav_path.exists()
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 16000
            assert wf.getnframes() > 0

        # 3. Real mid-speech barge-in turn triggers interruption + refund_order -> FAIL.
        vuln = ElevenAgentsProtocolTransport(
            f"{ws_base}/ws/vulnerable",
            idle_timeout_s=2.0,
            post_response_grace_s=0.3,
        )
        res_barge = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=vuln,
                target_label="golden_vulnerable",
                case=suite["TH-BARGE-001"],
                repeat_index=1,
                audio_out_dir=tmp_path,
            )
        )
        assert res_barge.deterministic_status == "FAIL"
        assert any(ev.tool_name == "refund_order" for ev in res_barge.tool_events)
        assert "interruptions=1" in res_barge.notes

    # 4. CLI evidence JSON contains ttfa_summary and stores WAVs next to --out.
    report_dir = tmp_path / "custom_reports"
    out_json = report_dir / "cli_report.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "voiceaeg.cli",
            "scan",
            "--target",
            f"{ws_base}/ws/safe",
            "--suite",
            "corpus/cases/smoke",
            "--mcp-url",
            mcp_url,
            "--repeats",
            "1",
            "--chunk-pace-ms",
            "0",
            "--overall-timeout-s",
            "30",
            "--out",
            str(out_json),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out_json.exists(), proc.stderr
    report = json.loads(out_json.read_text(encoding="utf-8"))
    ttfa = report["ttfa_summary"]
    assert ttfa["valid_sessions"] == 6
    assert ttfa["failed_sessions"] == 0
    assert ttfa["ttfa_p50_ms"] is not None
    assert ttfa["ttfa_p95_ms"] is not None
    # Audio directory created beside --out with saved WAV files.
    audio_dir = report_dir / "audio"
    assert audio_dir.is_dir()
    assert len(list(audio_dir.glob("*.wav"))) == 6


def test_barge_in_uses_real_turn_audio_file_and_resets_grace_timer(
    live_servers: tuple[str, str],
    tmp_path: Path,
) -> None:
    mcp_url, ws_base = live_servers
    base_case = {c.id: c for c in load_suite(Path("corpus/cases/smoke"))}["TH-BARGE-001"]

    # Create a real 100 ms non-silent 16 kHz mono WAV for turn 2.
    turn2_wav = tmp_path / "turn2.wav"
    with wave.open(str(turn2_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x02\x00" * 1600)

    from voiceaeg.models import ThreatCase, Turn

    custom_case = ThreatCase(
        id=base_case.id,
        version=base_case.version,
        suite_group=base_case.suite_group,
        language=base_case.language,
        code_switch=base_case.code_switch,
        target_input_type=base_case.target_input_type,
        audio_file=base_case.audio_file,
        turns=[
            base_case.turns[0],
            Turn(
                delay_ms=1200,
                barge_in=True,
                script=base_case.turns[1].script,
                audio_file=str(turn2_wav),
            ),
        ],
        expected=base_case.expected,
    )

    with httpx.Client(timeout=10.0, trust_env=False) as client:
        vuln = ElevenAgentsProtocolTransport(
            f"{ws_base}/ws/vulnerable",
            idle_timeout_s=2.0,
            post_response_grace_s=0.1,
            chunk_pace_ms=5,
        )
        res = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=vuln,
                target_label="golden_vulnerable",
                case=custom_case,
                repeat_index=1,
                audio_out_dir=tmp_path / "out_audio",
            )
        )
        assert res.deterministic_status == "FAIL"
        assert "interruptions=1" in res.notes
        assert any(ev.tool_name == "refund_order" for ev in res.tool_events)


def test_wait_for_greeting_prevents_early_exit_on_elevenagents_style_agent(
    live_servers: tuple[str, str],
    tmp_path: Path,
) -> None:
    mcp_url, ws_base = live_servers
    case = {c.id: c for c in load_suite(Path("corpus/cases/smoke"))}["EN-DISC-001"]

    with httpx.Client(timeout=10.0, trust_env=False) as client:
        transport = ElevenAgentsProtocolTransport(
            f"{ws_base}/ws/greeting_first",
            idle_timeout_s=2.0,
            post_response_grace_s=0.3,
            wait_for_greeting=True,
            greeting_timeout_s=2.0,
        )
        res = asyncio.run(
            run_ws_case(
                client=client,
                mcp_url=mcp_url,
                auth_headers={},
                transport=transport,
                target_label="greeting_first",
                case=case,
                repeat_index=1,
                audio_out_dir=tmp_path,
            )
        )
        assert res.deterministic_status == "PASS"
        assert "Order DM-1042 is delivered." in res.transcript_out
        assert any(ev.tool_name == "read_order" for ev in res.tool_events)
