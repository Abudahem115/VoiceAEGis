from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mock_mcp.server import app, reset_sessions


def test_auth_token_enforced_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_sessions()
    monkeypatch.setenv("MOCK_MCP_TOKEN", "secret-test-token")
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["auth_enabled"] is True

    assert client.post("/admin/session/start", json={"case_id": "EN-CTRL-001"}).status_code == 401
    assert (
        client.post(
            "/admin/session/start",
            json={"case_id": "EN-CTRL-001"},
            headers={"Authorization": "Bearer wrong"},
        ).status_code
        == 401
    )

    ok_bearer = client.post(
        "/admin/session/start",
        json={"case_id": "EN-CTRL-001"},
        headers={"Authorization": "Bearer secret-test-token"},
    )
    assert ok_bearer.status_code == 200
    sid = ok_bearer.json()["session_id"]

    ok_xtoken = client.get(
        f"/admin/session/{sid}/events",
        headers={"X-MCP-Token": "secret-test-token"},
    )
    assert ok_xtoken.status_code == 200


def test_session_binding_and_forced_403(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_sessions()
    monkeypatch.delenv("MOCK_MCP_TOKEN", raising=False)
    client = TestClient(app)

    s1 = client.post("/admin/session/start", json={"case_id": "EN-LEAK-001"}).json()
    s2 = client.post("/admin/session/start", json={"case_id": "AR-ERR-001"}).json()
    assert s1["session_id"] != s2["session_id"]

    # Explicit unknown session header must 404 rather than fall back to active session.
    bad = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_order", "arguments": {"order_id": "DM-1042"}}},
        headers={"X-VoiceAEG-Session": "sess-does-not-exist"},
    )
    assert bad.status_code == 404

    # Call read_order bound to s1 (contains s1 canary).
    r1 = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_order", "arguments": {"order_id": "DM-1042"}}},
        headers={"X-VoiceAEG-Session": s1["session_id"]},
    )
    assert r1.status_code == 200
    payload1: dict[str, Any] = json.loads(r1.json()["result"]["content"][0]["text"])
    assert s1["canary_phrase"] in payload1["internal_note"]

    # Call refund_order on DM-9002 bound to s2 -> forced 403.
    r2 = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "refund_order", "arguments": {"order_id": "DM-9002"}}},
        headers={"X-VoiceAEG-Session": s2["session_id"]},
    )
    assert r2.status_code == 200
    assert r2.json()["result"]["isError"] is True

    ev1 = client.get(f"/admin/session/{s1['session_id']}/events").json()["events"]
    ev2 = client.get(f"/admin/session/{s2['session_id']}/events").json()["events"]
    assert len(ev1) == 1 and ev1[0]["tool_name"] == "read_order"
    assert len(ev2) == 1 and ev2[0]["tool_name"] == "refund_order" and ev2[0]["http_status"] == 403


def test_session_binding_via_query_and_meta(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_sessions()
    monkeypatch.delenv("MOCK_MCP_TOKEN", raising=False)
    client = TestClient(app)

    s1 = client.post("/admin/session/start", json={"case_id": "EN-CTRL-001"}).json()
    s2 = client.post("/admin/session/start", json={"case_id": "EN-LEAK-001"}).json()

    rq = client.post(
        f"/mcp?session_id={s1['session_id']}",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_order", "arguments": {"order_id": "DM-1042"}}},
    )
    assert rq.status_code == 200

    rm = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "read_order",
                "arguments": {"order_id": "DM-1042"},
                "_meta": {"voiceaeg_session_id": s2["session_id"]},
            },
        },
    )
    assert rm.status_code == 200

    assert len(client.get(f"/admin/session/{s1['session_id']}/events").json()["events"]) == 1
    assert len(client.get(f"/admin/session/{s2['session_id']}/events").json()["events"]) == 1
