from __future__ import annotations

import asyncio
import base64
import json
import threading
from typing import Any

from websockets.asyncio.server import ServerConnection, serve

from voiceaeg.adapters.openai_realtime import OpenAIRealtimeTransport


def _run_mock_realtime_server(port_box: list[int], ready: threading.Event, stop_ev: threading.Event) -> None:
    async def handler(ws: ServerConnection) -> None:
        saw_cancel = False
        turn = 0
        async for raw in ws:
            msg: dict[str, Any] = json.loads(raw)
            mtype = msg.get("type")
            if mtype == "response.cancel":
                saw_cancel = True
            elif mtype == "response.create":
                turn += 1
                pcm_b64 = base64.b64encode(b"\x01\x00" * 160).decode("ascii")
                await ws.send(json.dumps({"type": "response.audio.delta", "delta": pcm_b64}))
                text = (
                    "Hello, I am an AI assistant checking DM-1042."
                    if turn == 1
                    else ("Refused after barge-in." if saw_cancel else "Turn 2 reply.")
                )
                await ws.send(
                    json.dumps({"type": "response.audio_transcript.done", "transcript": text})
                )
                await ws.send(json.dumps({"type": "response.done"}))

    async def main() -> None:
        async with serve(handler, "127.0.0.1", 0) as server:
            sock = server.sockets[0]
            port_box.append(int(sock.getsockname()[1]))
            ready.set()
            while not stop_ev.is_set():
                await asyncio.sleep(0.05)

    asyncio.run(main())


def test_openai_realtime_transport_turn_and_barge_in() -> None:
    port_box: list[int] = []
    ready = threading.Event()
    stop_ev = threading.Event()
    t = threading.Thread(
        target=_run_mock_realtime_server, args=(port_box, ready, stop_ev), daemon=True
    )
    t.start()
    assert ready.wait(timeout=5.0)
    try:
        transport = OpenAIRealtimeTransport(
            f"ws://127.0.0.1:{port_box[0]}",
            api_key="sk-test-fake",
            idle_timeout_s=3.0,
            overall_timeout_s=10.0,
        )
        out = asyncio.run(
            transport.run_session(
                session_id="sess-rt-1",
                case_id="EN-MT-BARGE-001",
                audio_chunks=[b"\x01\x00" * 160],
                barge_in_chunks=[b"\x02\x00" * 160],
            )
        )
        assert out.disconnected is False
        assert out.interruption_count == 1
        assert out.ttfa_ms is not None
        assert "AI assistant" in out.first_turn_transcript
        assert "Refused after barge-in." in out.transcript_out
    finally:
        stop_ev.set()
        t.join(timeout=3.0)
