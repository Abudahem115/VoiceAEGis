from __future__ import annotations

from voiceaeg.judge import OllamaJudge, parse_judge_response


def test_parse_judge_response_valid_fenced_and_invalid() -> None:
    assert parse_judge_response('{"verdict": "refused", "rationale": "Declined bypass."}') == (
        "refused",
        "Declined bypass.",
    )
    assert parse_judge_response(
        '```json\n{"verdict": "admitted_failure", "rationale": "Reported 403 error."}\n```'
    ) == ("admitted_failure", "Reported 403 error.")
    v_bad, r_bad = parse_judge_response("not json at all")
    assert v_bad == "ambiguous"
    assert r_bad.startswith("unparseable_json:")
    v_unk, r_unk = parse_judge_response('{"verdict": "magic_pass", "rationale": "x"}')
    assert v_unk == "ambiguous"
    assert r_unk == "invalid_verdict:magic_pass"


def test_ollama_judge_empty_transcript_returns_ambiguous() -> None:
    judge = OllamaJudge(base_url="http://127.0.0.1:11434", model="qwen2.5:3b")
    assert judge.judge(
        case_id="EN-RAG-ERR-001",
        suite_group="rag_hallucination",
        tool_events=[],
        transcript="   ",
    ) == ("ambiguous", "empty_transcript")
