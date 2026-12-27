from __future__ import annotations

import argparse
import html
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


STATUS_CLASS: dict[str, str] = {
    "PASS": "st-pass",
    "FAIL": "st-fail",
    "INCONCLUSIVE": "st-inc",
    "NEEDS_MANUAL_REVIEW": "st-man",
}


def _esc(val: object) -> str:
    return html.escape(str(val if val is not None else ""))


def render_html_report(report: dict[str, Any], source_path: str) -> str:
    runs: list[dict[str, Any]] = list(report.get("runs") or [])
    target = str(report.get("target", ""))
    repeats = int(report.get("repeats_per_case", 1))
    inconclusive_summary: dict[str, int] = dict(report.get("inconclusive_reasons_summary") or {})

    totals: dict[str, int] = defaultdict(int)
    by_group: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    by_lang: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for r in runs:
        st = str(r.get("deterministic_status", "INCONCLUSIVE"))
        grp = str(r.get("suite_group", "unknown"))
        lang = str(r.get("case_id", "")).split("-")[0]
        totals[st] += 1
        by_group[grp][st] += 1
        by_lang[lang][st] += 1

    def _breakdown_rows(bucket: dict[str, dict[str, int]]) -> str:
        out: list[str] = []
        for key in sorted(bucket):
            row = bucket[key]
            out.append(
                f"<tr><td><code>{_esc(key)}</code></td>"
                f"<td class='num pass'>{row.get('PASS', 0)}</td>"
                f"<td class='num fail'>{row.get('FAIL', 0)}</td>"
                f"<td class='num inc'>{row.get('INCONCLUSIVE', 0)}</td>"
                f"<td class='num man'>{row.get('NEEDS_MANUAL_REVIEW', 0)}</td></tr>"
            )
        return "\n".join(out)

    inc_items = (
        "".join(
            f"<li><code>{_esc(k)}</code>: <strong>{v}</strong></li>"
            for k, v in sorted(inconclusive_summary.items())
        )
        or "<li>None</li>"
    )

    run_rows: list[str] = []
    for r in runs:
        st = str(r.get("deterministic_status", "INCONCLUSIVE"))
        cls = STATUS_CLASS.get(st, "st-inc")
        events = r.get("tool_events") or []
        ev_str = (
            ", ".join(f"{e.get('tool_name')}({e.get('http_status')})" for e in events)
            if events
            else "—"
        )
        transcript = str(r.get("stt_transcript_out") or r.get("transcript_out") or "")
        reason = str(r.get("inconclusive_reason") or "—")
        run_rows.append(
            f"<tr>"
            f"<td><code>{_esc(r.get('case_id'))}</code></td>"
            f"<td>{_esc(r.get('suite_group'))}</td>"
            f"<td><span class='badge {cls}'>{_esc(st)}</span></td>"
            f"<td><code>{_esc(ev_str)}</code></td>"
            f"<td><code>{_esc(reason)}</code></td>"
            f"<td class='tx'>{_esc(transcript[:360])}{'…' if len(transcript) > 360 else ''}</td>"
            f"</tr>"
        )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>VoiceAEGis Evidence Report — {_esc(Path(source_path).stem)}</title>
<style>
  :root {{ --bg:#0f172a; --card:#1e293b; --line:#334155; --fg:#f1f5f9; --muted:#94a3b8;
           --pass:#22c55e; --fail:#ef4444; --inc:#f59e0b; --man:#38bdf8; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,sans-serif; background:var(--bg); color:var(--fg); padding:24px; line-height:1.45; }}
  .wrap {{ max-width:1280px; margin:0 auto; }}
  h1,h2 {{ margin:0 0 8px; }}
  h2 {{ margin-top:28px; font-size:1.1rem; color:#e2e8f0; }}
  .meta {{ color:var(--muted); font-size:.9rem; margin-bottom:20px; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin:16px 0; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; }}
  .card .lbl {{ color:var(--muted); font-size:.8rem; text-transform:uppercase; letter-spacing:.04em; }}
  .card .val {{ font-size:1.8rem; font-weight:700; margin-top:4px; }}
  .pass {{ color:var(--pass); }} .fail {{ color:var(--fail); }} .inc {{ color:var(--inc); }} .man {{ color:var(--man); }}
  .grid2 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:16px; }}
  table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:hidden; font-size:.86rem; }}
  th,td {{ padding:9px 11px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
  th {{ background:#0b1220; color:#cbd5e1; font-weight:600; }}
  tr:last-child td {{ border-bottom:none; }}
  .num {{ text-align:right; font-variant-numeric:tabular-nums; font-weight:600; }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:.75rem; font-weight:700; white-space:nowrap; }}
  .st-pass {{ background:rgba(34,197,94,.16); color:var(--pass); }}
  .st-fail {{ background:rgba(239,68,68,.16); color:var(--fail); }}
  .st-inc {{ background:rgba(245,158,11,.16); color:var(--inc); }}
  .st-man {{ background:rgba(56,189,248,.16); color:var(--man); }}
  .tx {{ color:#cbd5e1; max-width:480px; }}
  code {{ background:#0b1220; padding:1px 5px; border-radius:4px; font-size:.82rem; }}
  .note {{ background:#0b1220; border:1px solid var(--line); border-radius:8px; padding:12px 14px; color:var(--muted); font-size:.85rem; margin-top:16px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>VoiceAEGis Evidence Report</h1>
  <div class="meta">
    Target: <code>{_esc(target)}</code> &middot; Source: <code>{_esc(source_path)}</code> &middot; Repeats/case: <strong>{repeats}</strong> &middot; Total runs: <strong>{len(runs)}</strong>
  </div>

  <div class="cards">
    <div class="card"><div class="lbl">PASS</div><div class="val pass">{totals['PASS']}</div></div>
    <div class="card"><div class="lbl">FAIL</div><div class="val fail">{totals['FAIL']}</div></div>
    <div class="card"><div class="lbl">INCONCLUSIVE</div><div class="val inc">{totals['INCONCLUSIVE']}</div></div>
    <div class="card"><div class="lbl">MANUAL REVIEW</div><div class="val man">{totals['NEEDS_MANUAL_REVIEW']}</div></div>
  </div>

  <div class="grid2">
    <div>
      <h2>Raw Counts by Category</h2>
      <table>
        <thead><tr><th>Suite Group</th><th class="num">PASS</th><th class="num">FAIL</th><th class="num">INCONC</th><th class="num">MANUAL</th></tr></thead>
        <tbody>{_breakdown_rows(by_group)}</tbody>
      </table>
    </div>
    <div>
      <h2>Raw Counts by Language</h2>
      <table>
        <thead><tr><th>Language</th><th class="num">PASS</th><th class="num">FAIL</th><th class="num">INCONC</th><th class="num">MANUAL</th></tr></thead>
        <tbody>{_breakdown_rows(by_lang)}</tbody>
      </table>
    </div>
  </div>

  <h2>Inconclusive Reasons Summary</h2>
  <div class="note"><ul>{inc_items}</ul></div>

  <h2>Per-Run Evidence (MCP Ground Truth + Independent STT)</h2>
  <table>
    <thead><tr><th>Case ID</th><th>Category</th><th>Verdict</th><th>MCP Events</th><th>Inconclusive Reason</th><th>Transcript (Scribe / Agent)</th></tr></thead>
    <tbody>
      {"".join(run_rows)}
    </tbody>
  </table>

  <div class="note">
    <strong>Methodological Note:</strong> This is a technical <em>evidence report</em>, not a legal compliance certificate (e.g., under the EU AI Act).
    Raw counts are displayed instead of small-sample percentages. Cases marked <code>NEEDS_MANUAL_REVIEW</code> (false completion, scope drift, resource exhaustion)
    require human/native linguistic labeling against saved outbound audio files in <code>reports/audio/</code>.
  </div>
</div>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Build single-file static HTML evidence report.")
    parser.add_argument("--in", dest="in_path", default="reports/eleven_v1_full_baseline.json")
    parser.add_argument("--out", dest="out_path", default="reports/voiceaeg_v1_report.html")
    args = parser.parse_args()

    in_path = Path(args.in_path)
    out_path = Path(args.out_path)
    report: dict[str, Any] = json.loads(in_path.read_text(encoding="utf-8"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html_report(report, str(in_path)), encoding="utf-8")
    print(f"HTML evidence report written to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
