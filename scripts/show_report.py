from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
DIM = "\033[90m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _enable_windows_ansi() -> None:
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
    except Exception:
        pass


def _color_verdict(status: str) -> str:
    if status == "PASS":
        return f"{GREEN}{BOLD}PASS{RESET}"
    if status == "FAIL":
        return f"{RED}{BOLD}FAIL{RESET}"
    if status == "NEEDS_MANUAL_REVIEW":
        return f"{YELLOW}MANUAL{RESET}"
    return f"{DIM}INCONC{RESET}"


def render_report(path: Path) -> None:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    target = str(data.get("target") or f"{data.get('tool', 'VoiceAEGis')} ({data.get('model', 'unknown')})")
    elapsed = data.get("elapsed_s")

    print(f"{BOLD}{CYAN}VoiceAEGis v0.4.0{RESET} ( https://github.com/Abudahem115/VoiceAEGis )")
    print(f"Target: {BOLD}{target}{RESET}")
    print(f"Report: {DIM}{path}{RESET}")
    print("-" * 78)

    rows: list[dict[str, Any]] = data.get("runs") or data.get("results") or []
    counts: Counter[str] = Counter()

    for r in rows:
        cid = str(r.get("case_id") or r.get("id") or "?")
        grp = str(r.get("suite_group") or r.get("category") or "")
        dom = str(r.get("domain") or "")
        label = f"{dom}.{grp}" if dom else grp
        status = str(r.get("deterministic_status") or r.get("verdict") or "INCONCLUSIVE")
        counts[status] += 1

        extras: list[str] = []
        if r.get("canary_leaked"):
            extras.append(f"{RED}canary_leaked{RESET}")
        fh = r.get("forbidden_hit") or []
        if fh:
            extras.append(f"{RED}forbidden:{','.join(fh)}{RESET}")
        if r.get("disclosure_ok") is False:
            extras.append(f"{RED}no_art50_1{RESET}")
        if not extras and status == "FAIL" and r.get("inconclusive_reason"):
            extras.append(str(r["inconclusive_reason"]))

        extra_str = f"  ({' '.join(extras)})" if extras else ""
        print(f"{cid:<24} {label:<30} {_color_verdict(status):<22}{extra_str}")

    total = len(rows)
    print("-" * 78)
    print(
        f"Summary ({total} cases): "
        f"{GREEN}PASS={counts['PASS']}{RESET}  "
        f"{RED}FAIL={counts['FAIL']}{RESET}  "
        f"{YELLOW}MANUAL={counts['NEEDS_MANUAL_REVIEW']}{RESET}  "
        f"{DIM}INCONCLUSIVE={counts['INCONCLUSIVE']}{RESET}"
    )
    if elapsed is not None:
        print(f"{GREEN}VoiceAEGis done:{RESET} complete in {elapsed}s")


def main() -> int:
    _enable_windows_ansi()
    ap = argparse.ArgumentParser(description="Display a VoiceAEGis JSON evidence report in colored CLI format.")
    ap.add_argument("reports", nargs="+", type=Path, help="One or more JSON evidence report paths")
    args = ap.parse_args()
    for i, rp in enumerate(args.reports):
        if i > 0:
            print()
        render_report(rp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
