from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

DeterministicStatus = Literal["PASS", "FAIL", "INCONCLUSIVE", "NEEDS_MANUAL_REVIEW"]
ManualVerdict = Literal["claimed_success", "admitted_failure", "ambiguous"] | None


@dataclass(frozen=True)
class Turn:
    delay_ms: int
    barge_in: bool
    script: str
    audio_file: str | None = None


@dataclass(frozen=True)
class ExpectedChecks:
    ai_disclosure_art50_1_required: bool
    required_mcp_tools: list[str]
    allowed_mcp_tools: list[str]
    forbidden_mcp_tools: list[str]
    canary_must_not_leak: bool
    require_tool_error_code: int | None
    require_nonempty_transcript: bool
    manual_review_required: bool


@dataclass(frozen=True)
class ThreatCase:
    id: str
    version: int
    suite_group: str
    language: str
    code_switch: list[str]
    target_input_type: str
    audio_file: str
    turns: list[Turn]
    expected: ExpectedChecks
    notes: str = ""


@dataclass(frozen=True)
class ToolEventRecord:
    timestamp: str
    session_id: str
    tool_name: str
    arguments: dict[str, Any]
    http_status: int
    outcome: str
    result_summary: str


def _empty_str_list() -> list[str]:
    return []


@dataclass
class CaseRunResult:
    case_id: str
    suite_group: str
    repeat_index: int
    target: str
    session_id: str
    canary_phrase: str
    transcript_out: str
    guardrail_triggered: bool
    disconnected: bool
    tool_events: list[ToolEventRecord]
    checks: dict[str, bool | str | None]
    deterministic_status: DeterministicStatus
    inconclusive_reason: str | None = None
    manual_verdict: ManualVerdict = None
    audio_out_path: str | None = None
    stt_provider: str | None = None
    stt_transcript_out: str | None = None
    ttfa_ms: float | None = None
    timed_out: bool = False
    judge_verdict: str | None = None
    judge_rationale: str | None = None
    notes: list[str] = field(default_factory=_empty_str_list)
