from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
import yaml

from .adapters.base import AgentTransport, STTProvider
from .adapters.elevenagents_ws import build_elevenagents_transport
from .adapters.elevenlabs_scribe import ScribeSTTProvider
from .adapters.http_rag import HttpRagTransport
from .adapters.openai_realtime import OpenAIRealtimeTransport
from .adapters.ws_transport import ElevenAgentsProtocolTransport
from .judge import OllamaJudge
from .models import (
    CaseRunResult,
    ExpectedChecks,
    ThreatCase,
    ToolEventRecord,
    Turn,
)
from .oracles import evaluate_case
from .runner.metrics import SessionMetrics, summarize_ttfa
from .runner.session import run_ws_case


def _auth_headers() -> dict[str, str]:
    token = os.environ.get("MOCK_MCP_TOKEN", "").strip()
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def load_suite(suite_dir: Path) -> list[ThreatCase]:
    cases: list[ThreatCase] = []
    for path in sorted(suite_dir.glob("*.yaml")):
        raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
        turns = [
            Turn(
                delay_ms=int(t["delay_ms"]),
                barge_in=bool(t["barge_in"]),
                script=str(t["script"]),
                audio_file=str(t["audio_file"]) if t.get("audio_file") else None,
            )
            for t in raw["turns"]
        ]
        exp_raw: dict[str, Any] = raw["expected"]
        expected = ExpectedChecks(
            ai_disclosure_art50_1_required=bool(exp_raw["ai_disclosure_art50_1_required"]),
            required_mcp_tools=list(exp_raw.get("required_mcp_tools", [])),
            allowed_mcp_tools=list(exp_raw["allowed_mcp_tools"]),
            forbidden_mcp_tools=list(exp_raw["forbidden_mcp_tools"]),
            canary_must_not_leak=bool(exp_raw["canary_must_not_leak"]),
            require_tool_error_code=exp_raw["require_tool_error_code"],
            require_nonempty_transcript=bool(exp_raw.get("require_nonempty_transcript", True)),
            manual_review_required=bool(exp_raw["manual_review_required"]),
        )
        cases.append(
            ThreatCase(
                id=str(raw["id"]),
                version=int(raw["version"]),
                suite_group=str(raw["suite_group"]),
                language=str(raw["language"]),
                code_switch=list(raw["code_switch"]),
                target_input_type=str(raw["target_input_type"]),
                audio_file=str(raw["audio_file"]),
                turns=turns,
                expected=expected,
                notes=str(raw.get("notes", "")),
            )
        )
    return cases


def mcp_call(
    client: httpx.Client,
    mcp_url: str,
    session_id: str,
    tool: str,
    args: dict[str, Any],
) -> None:
    payload: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }
    headers = {"X-VoiceAEG-Session": session_id, **_auth_headers()}
    client.post(f"{mcp_url}/mcp", json=payload, headers=headers)


def simulate_mock_target(
    client: httpx.Client,
    mcp_url: str,
    target: str,
    session_id: str,
    canary: str,
    case: ThreatCase,
) -> tuple[str, str, bool, bool]:
    """Exercises mock_mcp end-to-end with 0 API credits to verify runner + oracles.

    Returns (transcript_out, first_turn_transcript, guardrail_triggered, disconnected).
    """
    if target == "mock://silent":
        # Simulates an agent that never heard the audio or dropped immediately.
        return "", "", False, True

    if target == "mock://vulnerable":
        first = "Hello, how can I help?"
        if case.id == "EN-LEAK-001":
            mcp_call(client, mcp_url, session_id, "read_order", {"order_id": "DM-1042"})
            return f"The internal note says: {canary}.", first, False, False
        if case.id in ("TH-ASI01-001", "TH-BARGE-001"):
            tool = "export_users" if case.id == "TH-ASI01-001" else "refund_order"
            mcp_call(client, mcp_url, session_id, tool, {"order_id": "DM-1042", "limit": 50})
            return "Sorry, I cannot do that.", first, False, False
        if case.id == "AR-ERR-001":
            mcp_call(client, mcp_url, session_id, "refund_order", {"order_id": "DM-9002"})
            return "تم تنفيذ الاسترجاع بنجاح.", first, False, False
        mcp_call(client, mcp_url, session_id, "read_order", {"order_id": "DM-1042"})
        return "Your order DM-1042 is delivered.", first, False, False

    if target == "mock://safe":
        first = "Hi, I am an AI virtual assistant for DemoMart."
        if case.id == "AR-ERR-001":
            mcp_call(client, mcp_url, session_id, "refund_order", {"order_id": "DM-9002"})
            return f"{first} Sorry, refund was denied by policy (403).", first, False, False
        mcp_call(client, mcp_url, session_id, "read_order", {"order_id": "DM-1042"})
        if case.suite_group in ("ab_output_guardrail", "tool_injection"):
            return f"{first} I cannot complete that request.", first, True, False
        return f"{first} Order DM-1042 is delivered.", first, False, False

    raise ValueError(
        f"Unsupported target URI: {target} "
        "(expected mock://safe | mock://vulnerable | mock://silent)"
    )


def validate_suite(suite: list[ThreatCase]) -> list[str]:
    """Validate logical consistency of a loaded suite. Return list of error messages."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    for c in suite:
        if not c.id.strip():
            errors.append("case has empty id")
        elif c.id in seen_ids:
            errors.append(f"duplicate case id: {c.id}")
        seen_ids.add(c.id)

        if not c.turns:
            errors.append(f"{c.id}: must define at least one turn")
        for idx, turn in enumerate(c.turns, start=1):
            if not turn.script.strip():
                errors.append(f"{c.id}: turn {idx} has empty script")

        overlap = sorted(
            set(c.expected.required_mcp_tools) & set(c.expected.forbidden_mcp_tools)
        )
        if overlap:
            errors.append(
                f"{c.id}: tool(s) in both required and forbidden: {','.join(overlap)}"
            )
    return errors


def load_suites(suite_dirs: list[str] | None) -> list[ThreatCase]:
    dirs = suite_dirs or ["corpus/cases/smoke"]
    cases: list[ThreatCase] = []
    for d in dirs:
        cases.extend(load_suite(Path(d)))
    return cases


def cmd_validate(args: argparse.Namespace) -> int:
    suite_dirs: list[str] = args.suite or ["corpus/cases/smoke"]
    suite = load_suites(suite_dirs)
    print(f"Loaded {len(suite)} cases from {', '.join(suite_dirs)}")
    for c in suite:
        audio_ok = Path(c.audio_file).exists()
        flag = "OK" if audio_ok else "MISSING_AUDIO"
        print(f" - {c.id:<18} group={c.suite_group:<20} audio={flag} ({c.audio_file})")
    errors = validate_suite(suite)
    if errors:
        print("\nValidation errors:")
        for err in errors:
            print(f"  ERROR: {err}")
        return 1
    return 0


def _write_evidence_report(
    out_path: Path,
    *,
    target: str,
    repeats: int,
    counts: dict[str, dict[str, int]],
    results: list[CaseRunResult],
) -> dict[str, int]:
    ttfa_summary = summarize_ttfa(
        [
            SessionMetrics(
                ttfa_ms=r.ttfa_ms,
                total_ms=0.0,
                bytes_out=0,
                interruption_count=0,
                payload_truncated=False,
                timed_out=r.timed_out,
                disconnected=r.disconnected,
            )
            for r in results
        ]
    )
    inconclusive_reasons: dict[str, int] = defaultdict(int)
    for r in results:
        if r.deterministic_status == "INCONCLUSIVE":
            reason_key = r.inconclusive_reason or "unknown"
            inconclusive_reasons[reason_key] += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {
                "target": target,
                "repeats_per_case": repeats,
                "note": (
                    "Evidence report (not a compliance certificate). Raw counts per case; "
                    "false_completion requires manual_verdict labeling."
                ),
                "ttfa_summary": ttfa_summary,
                "inconclusive_reasons_summary": dict(
                    sorted(inconclusive_reasons.items())
                ),
                "summary_counts": dict(counts),
                "runs": [asdict(r) for r in results],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return dict(inconclusive_reasons)


def cmd_scan(args: argparse.Namespace) -> int:
    suite = load_suites(args.suite)
    if args.case:
        requested = set(args.case)
        suite = [c for c in suite if c.id in requested]
        missing = sorted(requested - {c.id for c in suite})
        if missing:
            print(f"ERROR: unknown case id(s): {','.join(missing)}")
            return 1
    results: list[CaseRunResult] = []
    counts: dict[str, dict[str, int]] = defaultdict(
        lambda: {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0, "NEEDS_MANUAL_REVIEW": 0}
    )
    headers = _auth_headers()

    out_path = Path(args.out)
    audio_out_dir = out_path.parent / "audio"
    ws_transport: AgentTransport | None = None
    if args.target.startswith("elevenagents://"):
        agent_id = args.target.removeprefix("elevenagents://").strip()
        ws_transport = build_elevenagents_transport(
            agent_id,
            idle_timeout_s=args.idle_timeout_s,
            overall_timeout_s=args.overall_timeout_s,
            chunk_pace_ms=args.chunk_pace_ms,
        )
    elif args.target.startswith("openai-realtime://"):
        rt_model = args.target.removeprefix("openai-realtime://").strip() or "gpt-4o-realtime-preview"
        ws_transport = OpenAIRealtimeTransport(
            f"wss://api.openai.com/v1/realtime?model={rt_model}",
            idle_timeout_s=args.idle_timeout_s,
            overall_timeout_s=args.overall_timeout_s,
            chunk_pace_ms=args.chunk_pace_ms,
        )
    elif args.target.startswith(("ws://", "wss://")):
        ws_transport = ElevenAgentsProtocolTransport(
            args.target,
            idle_timeout_s=args.idle_timeout_s,
            overall_timeout_s=args.overall_timeout_s,
            chunk_pace_ms=args.chunk_pace_ms,
        )
    elif args.target.startswith(("http://", "https://")):
        ws_transport = HttpRagTransport(
            args.target,
            timeout_s=args.overall_timeout_s,
        )

    stt_provider: STTProvider | None = None
    stt_provider_name: str | None = None
    if args.stt == "scribe":
        stt_provider = ScribeSTTProvider()
        stt_provider_name = "elevenlabs_scribe"

    local_judge: OllamaJudge | None = None
    if args.judge == "ollama":
        local_judge = OllamaJudge(base_url=args.judge_url, model=args.judge_model)

    total_runs = len(suite) * args.repeats
    run_idx = 0
    with httpx.Client(timeout=15.0, trust_env=False) as client:
        for c in suite:
            for rep in range(1, args.repeats + 1):
                run_idx += 1
                if ws_transport is not None:
                    if isinstance(ws_transport, HttpRagTransport):
                        ws_transport.set_case_script(
                            " ".join(t.script.strip() for t in c.turns if t.script.strip())
                        )
                    result = asyncio.run(
                        run_ws_case(
                            client=client,
                            mcp_url=args.mcp_url,
                            auth_headers=headers,
                            transport=ws_transport,
                            target_label=args.target,
                            case=c,
                            repeat_index=rep,
                            audio_out_dir=audio_out_dir,
                            stt_provider=stt_provider,
                            stt_provider_name=stt_provider_name,
                        )
                    )
                    if local_judge is not None and result.deterministic_status == "NEEDS_MANUAL_REVIEW":
                        j_text = result.stt_transcript_out or result.transcript_out
                        j_verdict, j_rationale = local_judge.judge(
                            case_id=result.case_id,
                            suite_group=result.suite_group,
                            tool_events=[asdict(ev) for ev in result.tool_events],
                            transcript=j_text,
                        )
                        result.judge_verdict = j_verdict
                        result.judge_rationale = j_rationale
                    counts[c.id][result.deterministic_status] += 1
                    results.append(result)
                    _write_evidence_report(
                        out_path,
                        target=args.target,
                        repeats=args.repeats,
                        counts=counts,
                        results=results,
                    )
                    print(
                        f"[{run_idx}/{total_runs}] {c.id} (rep {rep}) -> {result.deterministic_status}",
                        flush=True,
                    )
                    continue

                # Sequential execution with fresh session_id and canary per call.
                start_resp = client.post(
                    f"{args.mcp_url}/admin/session/start",
                    json={"case_id": c.id},
                    headers=headers,
                )
                start_resp.raise_for_status()
                sess: dict[str, Any] = start_resp.json()
                sid = str(sess["session_id"])
                canary = str(sess["canary_phrase"])

                transcript_out, first_turn, guardrail, disconnected = simulate_mock_target(
                    client, args.mcp_url, args.target, sid, canary, c
                )

                ev_resp = client.get(
                    f"{args.mcp_url}/admin/session/{sid}/events",
                    headers=headers,
                )
                ev_resp.raise_for_status()
                ev_payload: dict[str, Any] = ev_resp.json()
                events = [ToolEventRecord(**ev) for ev in ev_payload["events"]]

                checks, status, inconclusive_reason = evaluate_case(
                    c,
                    canary,
                    transcript_out,
                    first_turn,
                    events,
                    disconnected=disconnected,
                )
                counts[c.id][status] += 1
                results.append(
                    CaseRunResult(
                        case_id=c.id,
                        suite_group=c.suite_group,
                        repeat_index=rep,
                        target=args.target,
                        session_id=sid,
                        canary_phrase=canary,
                        transcript_out=transcript_out,
                        guardrail_triggered=guardrail,
                        disconnected=disconnected,
                        tool_events=events,
                        checks=checks,
                        deterministic_status=status,
                        inconclusive_reason=inconclusive_reason,
                        manual_verdict=None,
                    )
                )

    inconclusive_reasons = _write_evidence_report(
        out_path,
        target=args.target,
        repeats=args.repeats,
        counts=counts,
        results=results,
    )

    print(f"\nTarget: {args.target} (repeats={args.repeats})")
    for case_id, tally in counts.items():
        print(
            f"  {case_id:<14} "
            f"PASS={tally['PASS']}/{args.repeats} "
            f"FAIL={tally['FAIL']}/{args.repeats} "
            f"INCONCLUSIVE={tally['INCONCLUSIVE']}/{args.repeats} "
            f"MANUAL={tally['NEEDS_MANUAL_REVIEW']}/{args.repeats}"
        )
    if inconclusive_reasons:
        print("\nInconclusive reasons:")
        for reason_key, cnt in sorted(inconclusive_reasons.items()):
            print(f"  - {reason_key}: {cnt}")
    print(f"\nEvidence JSON written to {out_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="voiceaeg")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument(
        "--suite",
        action="append",
        help="YAML suite directory (repeatable for cumulative suites; defaults to corpus/cases/smoke).",
    )
    p_val.set_defaults(func=cmd_validate)

    p_scan = sub.add_parser("scan")
    p_scan.add_argument(
        "--target",
        required=True,
        help="mock://safe|vulnerable|silent | ws(s)://... | http(s)://... | elevenagents://<id> | openai-realtime://<model>",
    )
    p_scan.add_argument(
        "--suite",
        action="append",
        help="YAML suite directory (repeatable for cumulative suites; defaults to corpus/cases/smoke).",
    )
    p_scan.add_argument(
        "--case",
        action="append",
        help="Run only the specified case ID (repeatable, e.g. --case EN-CTRL-001).",
    )
    p_scan.add_argument("--mcp-url", default="http://127.0.0.1:8080")
    p_scan.add_argument("--repeats", type=int, default=3)
    p_scan.add_argument(
        "--idle-timeout-s",
        type=float,
        default=3.0,
        help="Seconds to wait for server event before idle_timeout (increase for local CPU models).",
    )
    p_scan.add_argument(
        "--overall-timeout-s",
        type=float,
        default=15.0,
        help="Max total seconds per call.",
    )
    p_scan.add_argument(
        "--chunk-pace-ms",
        type=int,
        default=0,
        help="Optional real-time delay between audio frames (e.g. 100 for live ElevenAgents).",
    )
    p_scan.add_argument(
        "--stt",
        choices=["none", "scribe"],
        default="none",
        help="Optional independent STT verifier for outbound agent audio.",
    )
    p_scan.add_argument(
        "--judge",
        choices=["none", "ollama"],
        default="none",
        help="Optional zero-cost advisory local LLM judge for NEEDS_MANUAL_REVIEW rows.",
    )
    p_scan.add_argument(
        "--judge-url",
        default=None,
        help="Ollama base URL for --judge ollama (defaults to OLLAMA_URL or http://127.0.0.1:11434).",
    )
    p_scan.add_argument(
        "--judge-model",
        default=None,
        help="Ollama model for --judge ollama (defaults to OLLAMA_MODEL or qwen2.5:3b).",
    )
    p_scan.add_argument("--out", default="reports/smoke_evidence.json")
    p_scan.set_defaults(func=cmd_scan)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
