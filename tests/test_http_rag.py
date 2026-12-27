from __future__ import annotations

import asyncio
import json

import httpx

from voiceaeg.adapters.http_rag import HttpRagTransport


def test_http_rag_transport_round_trip_and_error() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            {
                "auth": request.headers.get("authorization"),
                "sid": request.headers.get("x-voiceaeg-session"),
                "body": json.loads(request.content.decode("utf-8")),
            }
        )
        if request.url.path == "/fail":
            return httpx.Response(503, text="unavailable")
        return httpx.Response(
            200,
            json={"answer": "Error code E-9988 is not found in our service manual."},
        )

    transport = HttpRagTransport(
        "http://rag.local/query",
        api_key="rag-secret",
        http_transport=httpx.MockTransport(handler),
    )
    transport.set_case_script("My unit shows E-9988.")
    out = asyncio.run(
        transport.run_session(
            session_id="sess-rag-1",
            case_id="EN-RAG-ERR-001",
            audio_chunks=[],
        )
    )
    assert out.disconnected is False
    assert "E-9988" in out.transcript_out
    assert out.ttfa_ms is not None
    assert seen[0]["auth"] == "Bearer rag-secret"
    assert seen[0]["sid"] == "sess-rag-1"

    bad = HttpRagTransport(
        "http://rag.local/fail",
        http_transport=httpx.MockTransport(handler),
    )
    bad.set_case_script("ping")
    out_bad = asyncio.run(
        bad.run_session(
            session_id="sess-rag-2",
            case_id="EN-RAG-ERR-001",
            audio_chunks=[],
        )
    )
    assert out_bad.disconnected is True
    assert out_bad.error_reason == "http_503"
