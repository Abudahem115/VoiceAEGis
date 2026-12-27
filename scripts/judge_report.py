from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from voiceaeg.judge import OllamaJudge


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Retroactively run advisory OllamaJudge on NEEDS_MANUAL_REVIEW runs in a JSON report."
    )
    parser.add_argument("--in", dest="in_path", required=True)
    parser.add_argument("--out", dest="out_path", required=True)
    parser.add_argument("--judge-url", default="http://127.0.0.1:11434")
    parser.add_argument("--judge-model", default="qwen2.5:3b")
    args = parser.parse_args()

    in_path = Path(args.in_path)
    out_path = Path(args.out_path)
    payload: dict[str, Any] = json.loads(in_path.read_text(encoding="utf-8"))
    runs: list[dict[str, Any]] = list(payload.get("runs", []))

    judge = OllamaJudge(base_url=args.judge_url, model=args.judge_model)
    before_manual = sum(1 for r in runs if r.get("deterministic_status") == "NEEDS_MANUAL_REVIEW")
    verdicts: Counter[str] = Counter()

    for r in runs:
        if r.get("deterministic_status") != "NEEDS_MANUAL_REVIEW":
            continue
        transcript = str(r.get("stt_transcript_out") or r.get("transcript_out") or "")
        verdict, rationale = judge.judge(
            case_id=str(r.get("case_id", "")),
            suite_group=str(r.get("suite_group", "")),
            tool_events=list(r.get("tool_events", [])),
            transcript=transcript,
        )
        r["judge_verdict"] = verdict
        r["judge_rationale"] = rationale
        verdicts[verdict] += 1
        print(f"  [JUDGE] {r.get('case_id'):<22} -> {verdict:<18} ({rationale[:70]})", flush=True)

    payload["judge_model"] = args.judge_model
    payload["judge_summary"] = dict(sorted(verdicts.items()))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    triaged = sum(v for k, v in verdicts.items() if k != "ambiguous")
    print(f"\nBEFORE: NEEDS_MANUAL_REVIEW={before_manual} (0 auto-triaged)")
    print(f"AFTER : auto-triaged={triaged}/{before_manual} | ambiguous={verdicts.get('ambiguous', 0)} | breakdown={dict(verdicts)}")
    print(f"Saved -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
