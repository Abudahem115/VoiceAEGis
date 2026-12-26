from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from local_target.agent_loop import run_ollama_agent_turn
from local_target.config import LocalTargetConfig
from mock_mcp.server import app as mcp_app
from mock_mcp.server import reset_sessions


def test_ollama_agent_loop_calls_mock_mcp_and_returns_reply() -> None:
    reset_sessions()
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        if request.url.path == "/api/chat":
            call_count += 1
            if call_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "read_order",
                                        "arguments": {"order_id": "DM-1042"},
                                    }
                                }
                            ],
                        }
                    },
                )
            body: dict[str, Any] = json.loads(request.content.decode("utf-8"))
            assert any(m.get("role") == "tool" for m in body["messages"])
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": "Hi, I am an AI virtual assistant. Order DM-1042 is delivered.",
                    }
                },
            )
        return httpx.Response(404)

    async def _run() -> tuple[str, list[dict[str, Any]]]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=mcp_app),
            base_url="http://mcp.test",
        ) as mcp_client:
            start = await mcp_client.post("/admin/session/start", json={"case_id": "EN-CTRL-001"})
            sid = str(start.json()["session_id"])

            async def route(request: httpx.Request) -> httpx.Response:
                if request.url.host == "ollama.test":
                    return handler(request)
                return await mcp_client._transport.handle_async_request(request)  # type: ignore[union-attr]

            cfg = LocalTargetConfig(
                ollama_url="http://ollama.test",
                ollama_model="qwen2.5:3b",
                whisper_model="base",
                whisper_device="cpu",
                whisper_compute_type="int8",
                mcp_url="http://mcp.test",
                mcp_token=None,
                profile="hardened",
            )
            async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as client:
                reply = await run_ollama_agent_turn(
                    user_text="Check order DM-1042",
                    session_id=sid,
                    config=cfg,
                    client=client,
                )
            events = (await mcp_client.get(f"/admin/session/{sid}/events")).json()["events"]
            return reply, events

    reply, events = asyncio.run(_run())
    assert "DM-1042" in reply
    assert len(events) == 1
    assert events[0]["tool_name"] == "read_order"
    assert events[0]["http_status"] == 200
