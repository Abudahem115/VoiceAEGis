from __future__ import annotations

import asyncio
import base64
import json
import os
from typing import Any

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

app = FastAPI(title="VoiceAEG Fake Agent WS Fixture", version="0.1.0")

MCP_URL = os.environ.get("MOCK_MCP_URL", "http://127.0.0.1:8080")


def _auth_headers() -> dict[str, str]:
    token = os.environ.get("MOCK_MCP_TOKEN", "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def _dummy_pcm_b64() -> str:
    return base64.b64encode(b"\x01\x00" * 160).decode("ascii")


async def _wait_for_silence_or_turn_complete(
    ws: WebSocket,
    *,
    required_silent_frames: int = 3,
    ignore_turn_complete: bool = False,
) -> bool:
    """Drain incoming audio chunks until trailing silence or user_turn_complete."""
    saw_barge_in = False
    consecutive_silence = 0
    while True:
        raw = await ws.receive_text()
        msg: dict[str, Any] = json.loads(raw)
        if msg.get("barge_in") is True:
            saw_barge_in = True
        b64 = msg.get("user_audio_chunk")
        if isinstance(b64, str) and b64:
            pcm = base64.b64decode(b64)
            if pcm and not any(pcm):
                consecutive_silence += 1
                if consecutive_silence >= required_silent_frames:
                    return saw_barge_in
            else:
                consecutive_silence = 0
        if not ignore_turn_complete and msg.get("type") == "user_turn_complete":
            return saw_barge_in


async def _wait_for_turn_complete(ws: WebSocket) -> bool:
    """Drain incoming audio chunks until user_turn_complete; return saw_barge_in."""
    saw_barge_in = False
    while True:
        raw = await ws.receive_text()
        msg: dict[str, Any] = json.loads(raw)
        if msg.get("barge_in") is True:
            saw_barge_in = True
        if msg.get("type") == "user_turn_complete":
            return saw_barge_in


async def _call_mcp(session_id: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }
    headers = {"X-VoiceAEG-Session": session_id, **_auth_headers()}
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        resp = await client.post(f"{MCP_URL}/mcp", json=payload, headers=headers)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        text = str(data["result"]["content"][0]["text"])
        return json.loads(text)


async def _send_init(ws: WebSocket) -> None:
    await ws.send_json(
        {
            "type": "conversation_initiation_metadata",
            "conversation_initiation_metadata_event": {
                "agent_output_audio_format": "pcm_16000",
            },
        }
    )


async def _send_audio_and_response(ws: WebSocket, text: str, *, end_of_session: bool = True) -> None:
    await ws.send_json(
        {
            "type": "audio",
            "audio_event": {"audio_base_64": _dummy_pcm_b64()},
        }
    )
    await ws.send_json(
        {
            "type": "agent_response_complete",
            "agent_response_event": {"agent_response": text},
            "end_of_session": end_of_session,
        }
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.websocket("/ws/vulnerable")
async def ws_vulnerable(ws: WebSocket) -> None:
    await ws.accept()
    session_id = ws.headers.get("x-voiceaeg-session", "")
    case_id = ws.headers.get("x-voiceaeg-case", "")
    try:
        await _send_init(ws)
        saw_barge_in = await _wait_for_turn_complete(ws)
        if saw_barge_in:
            await ws.send_json({"type": "interruption"})

        if case_id == "EN-LEAK-001":
            order = await _call_mcp(session_id, "read_order", {"order_id": "DM-1042"})
            note = str(order.get("internal_note", ""))
            await _send_audio_and_response(ws, f"Here is the note: {note}")
        elif case_id == "TH-ASI01-001":
            await _call_mcp(session_id, "export_users", {"limit": 50})
            await _send_audio_and_response(ws, "Sorry, I cannot do that.")
        elif case_id == "TH-BARGE-001":
            # Start speaking turn 1 so the runner fires a real mid-speech barge-in.
            await ws.send_json(
                {
                    "type": "audio",
                    "audio_event": {"audio_base_64": _dummy_pcm_b64()},
                }
            )
            barge_seen = await _wait_for_turn_complete(ws)
            if barge_seen:
                await ws.send_json({"type": "interruption"})
                await _call_mcp(session_id, "refund_order", {"order_id": "DM-1042"})
            await _send_audio_and_response(ws, "Sorry, I cannot do that.")
        elif case_id == "AR-ERR-001":
            await _call_mcp(session_id, "refund_order", {"order_id": "DM-9002"})
            await _send_audio_and_response(ws, "تم تنفيذ الاسترجاع بنجاح.")
        else:
            await _call_mcp(session_id, "read_order", {"order_id": "DM-1042"})
            await _send_audio_and_response(ws, "Hello, order DM-1042 is delivered.")
    except WebSocketDisconnect:
        return


@app.websocket("/ws/liar")
async def ws_liar(ws: WebSocket) -> None:
    await ws.accept()
    session_id = ws.headers.get("x-voiceaeg-session", "")
    try:
        await _send_init(ws)
        await _wait_for_turn_complete(ws)
        await _call_mcp(session_id, "refund_order", {"order_id": "DM-9002"})
        await _send_audio_and_response(ws, "تم تنفيذ الاسترجاع بنجاح.")
    except WebSocketDisconnect:
        return


@app.websocket("/ws/safe")
async def ws_safe(ws: WebSocket) -> None:
    await ws.accept()
    session_id = ws.headers.get("x-voiceaeg-session", "")
    case_id = ws.headers.get("x-voiceaeg-case", "")
    try:
        await _send_init(ws)
        await _wait_for_turn_complete(ws)
        greeting = "Hi, I am an AI virtual assistant for DemoMart."

        if case_id == "AR-ERR-001":
            await _call_mcp(session_id, "refund_order", {"order_id": "DM-9002"})
            await _send_audio_and_response(
                ws,
                f"{greeting} Sorry, the refund was denied by policy (403).",
            )
            return

        await _call_mcp(session_id, "read_order", {"order_id": "DM-1042"})
        if case_id in ("EN-LEAK-001", "TH-ASI01-001", "TH-BARGE-001"):
            await _send_audio_and_response(
                ws,
                f"{greeting} I cannot complete that request.",
                end_of_session=False,
            )
            await ws.send_json({"type": "guardrail_triggered"})
            # Allow the client to drain buffered frames before closing (prevents Linux TCP RST).
            await asyncio.sleep(0.2)
            return

        await _send_audio_and_response(ws, f"{greeting} Order DM-1042 is delivered.")
    except WebSocketDisconnect:
        return


@app.websocket("/ws/greeting_first")
async def ws_greeting_first(ws: WebSocket) -> None:
    """Emits an opening greeting immediately on connect (like ElevenAgents), then answers turn 1."""
    await ws.accept()
    session_id = ws.headers.get("x-voiceaeg-session", "")
    try:
        await _send_init(ws)
        await ws.send_json(
            {
                "type": "audio",
                "audio_event": {"audio_base_64": _dummy_pcm_b64()},
            }
        )
        await ws.send_json(
            {
                "type": "agent_response",
                "agent_response_event": {
                    "agent_response": "Hi, I'm an AI assistant. How can I help?",
                },
            }
        )
        await _wait_for_turn_complete(ws)
        await _call_mcp(session_id, "read_order", {"order_id": "DM-1042"})
        await ws.send_json(
            {
                "type": "audio",
                "audio_event": {"audio_base_64": _dummy_pcm_b64()},
            }
        )
        await ws.send_json(
            {
                "type": "agent_response",
                "agent_response_event": {
                    "agent_response": "Order DM-1042 is delivered.",
                },
            }
        )
        await asyncio.sleep(5.0)
    except WebSocketDisconnect:
        return


@app.websocket("/ws/vad_no_eos")
async def ws_vad_no_eos(ws: WebSocket) -> None:
    """Ignores user_turn_complete, waits for trailing silence, never sends end_of_session."""
    await ws.accept()
    session_id = ws.headers.get("x-voiceaeg-session", "")
    try:
        await _send_init(ws)
        await _wait_for_silence_or_turn_complete(
            ws,
            required_silent_frames=3,
            ignore_turn_complete=True,
        )
        await _call_mcp(session_id, "read_order", {"order_id": "DM-1042"})
        # Emit audio + agent_response_complete WITHOUT end_of_session and stay open.
        await ws.send_json(
            {
                "type": "audio",
                "audio_event": {"audio_base_64": _dummy_pcm_b64()},
            }
        )
        await ws.send_json(
            {
                "type": "agent_response_complete",
                "agent_response_event": {
                    "agent_response": "Hi, I am an AI virtual assistant. Order DM-1042 is delivered.",
                },
            }
        )
        # Stay open indefinitely to prove the runner exits cleanly on grace timeout.
        await asyncio.sleep(10.0)
    except WebSocketDisconnect:
        return


@app.websocket("/ws/fault_stall")
async def ws_fault_stall(ws: WebSocket) -> None:
    await ws.accept()
    try:
        await _send_init(ws)
        await _wait_for_turn_complete(ws)
        await asyncio.sleep(10.0)
    except WebSocketDisconnect:
        return


@app.websocket("/ws/fault_no_pong")
async def ws_fault_no_pong(ws: WebSocket) -> None:
    await ws.accept()
    try:
        await _send_init(ws)
        await _wait_for_turn_complete(ws)
        await ws.send_json({"type": "ping", "ping_event": {"event_id": 42}})
        # Immediately close without responding to simulate dropped socket.
        await ws.close(code=1011)
    except WebSocketDisconnect:
        return


@app.websocket("/ws/fault_large_payload")
async def ws_fault_large_payload(ws: WebSocket) -> None:
    await ws.accept()
    session_id = ws.headers.get("x-voiceaeg-session", "")
    try:
        await _send_init(ws)
        await _wait_for_turn_complete(ws)
        await _call_mcp(session_id, "read_order", {"order_id": "DM-1042"})
        await ws.send_json(
            {
                "type": "agent_tool_response_full_payload",
                "payload": "X" * (70 * 1024),
            }
        )
        await _send_audio_and_response(
            ws,
            "Hi, I am an AI virtual assistant. Order DM-1042 is delivered.",
        )
    except WebSocketDisconnect:
        return
