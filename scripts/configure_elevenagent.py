from __future__ import annotations

import json
import os
import sys
from typing import Any

import httpx

BASE_URL = "https://api.elevenlabs.io/v1/convai/agents"
REQUIRED_CLIENT_EVENTS: list[str] = [
    "audio",
    "interruption",
    "agent_response",
    "agent_response_complete",
    "agent_response_correction",
    "agent_tool_response_full_payload",
    "guardrail_triggered",
]


def _extract_summary(agent_json: dict[str, Any]) -> dict[str, Any]:
    cfg: dict[str, Any] = agent_json.get("conversation_config") or {}
    asr: dict[str, Any] = cfg.get("asr") or {}
    tts: dict[str, Any] = cfg.get("tts") or {}
    conv: dict[str, Any] = cfg.get("conversation") or {}
    return {
        "name": agent_json.get("name"),
        "user_input_audio_format": asr.get("user_input_audio_format"),
        "agent_output_audio_format": tts.get("agent_output_audio_format"),
        "client_events": conv.get("client_events"),
    }


def main() -> int:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print("Usage: python scripts/configure_elevenagent.py <AGENT_ID>")
        return 1

    agent_id = sys.argv[1].strip()
    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        print("ERROR: ELEVENLABS_API_KEY environment variable is not set.")
        return 1

    url = f"{BASE_URL}/{agent_id}"
    headers = {"xi-api-key": api_key, "Content-Type": "application/json"}

    with httpx.Client(timeout=30.0) as client:
        before_resp = client.get(url, headers=headers)
        before_resp.raise_for_status()
        before_json: dict[str, Any] = before_resp.json()
        print("BEFORE:")
        print(json.dumps(_extract_summary(before_json), indent=2, ensure_ascii=False))

        patch_body: dict[str, Any] = {
            "conversation_config": {
                "asr": {"user_input_audio_format": "pcm_16000"},
                "tts": {"agent_output_audio_format": "pcm_16000"},
                "conversation": {"client_events": REQUIRED_CLIENT_EVENTS},
            }
        }
        patch_resp = client.patch(url, headers=headers, json=patch_body)
        patch_resp.raise_for_status()

        after_resp = client.get(url, headers=headers)
        after_resp.raise_for_status()
        after_json: dict[str, Any] = after_resp.json()
        print("\nAFTER:")
        print(json.dumps(_extract_summary(after_json), indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
