#!/usr/bin/env python3


import json
import os
import glob
import sys
from dataclasses import dataclass
from typing import Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SELECTED_ISSUES = os.path.join(BASE_DIR, "selected_issues.json")
TIMING_FILE = os.path.join(BASE_DIR, "timing_data.json")


@dataclass
class ReportEntry:
    instance_id: str
    repo: str
    difficulty: str
    wall_time_seconds: Optional[float]
    resolved: Optional[bool]
    patch_applied: Optional[bool]
    patch_size_chars: int
    ftp_success: int
    ftp_failure: int
    ptp_success: int
    ptp_failure: int


def _find_latest_eval_dir() -> Optional[str]:
    eval_base = os.path.join(BASE_DIR, "logs", "run_evaluation")
    if not os.path.isdir(eval_base):
        return None
    runs = sorted(glob.glob(os.path.join(eval_base, "*")), key=os.path.getmtime)
    if not runs:
        return None
    latest = runs[-1]
    claude_dir = os.path.join(latest, "claude-code")
    if os.path.isdir(claude_dir):
        return claude_dir
    return None


def _load_eval_results(eval_dir: str) -> dict:
    results = {}
    if not eval_dir or not os.path.isdir(eval_dir):
        return results
    for d in sorted(os.listdir(eval_dir)):
        rf = os.path.join(eval_dir, d, "report.json")
        if not os.path.exists(rf):
            continue
        with open(rf) as f:
            data = json.load(f)
        r = data.get(d, {})
        ftp = r.get("tests_status", {}).get("FAIL_TO_PASS", {})
        ptp = r.get("tests_status", {}).get("PASS_TO_PASS", {})
        results[d] = {
            "resolved": r.get("resolved"),
            "patch_successfully_applied": r.get("patch_successfully_applied"),
            "ftp_success": len(ftp.get("success", [])),
            "ftp_failure": len(ftp.get("failure", [])),
            "ptp_success": len(ptp.get("success", [])),
            "ptp_failure": len(ptp.get("failure", [])),
        }
    return results


def _load_timing_data() -> dict:
    if os.path.exists(TIMING_FILE):
        with open(TIMING_FILE) as f:
            return json.load(f)
    return {}


def _format_time(seconds: Optional[float]) -> str:
    if seconds is None:
        return "N/A"
    m, s = divmod(seconds, 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h:.0f}h {m:.0f}m {s:.0f}s"
    if m >= 1:
        return f"{m:.0f}m {s:.0f}s"
    return f"{s:.1f}s"


def build_entries() -> list:
    with open(SELECTED_ISSUES) as f:
        issues = json.load(f)

    eval_dir = _find_latest_eval_dir()
    eval_results = _load_eval_results(eval_dir)
    timing_data = _load_timing_data()

    entries = []
    for item in issues:
        iid = item["instance_id"]
        ev = eval_results.get(iid, {})
        ti = timing_data.get(iid, {})
        entries.append(ReportEntry(
            instance_id=iid,
            repo=item["repo"],
            difficulty=item.get("difficulty", ""),
            wall_time_seconds=ti.get("wall_time_seconds"),
            resolved=ev.get("resolved"),
            patch_applied=ev.get("patch_successfully_applied"),
            patch_size_chars=ti.get("patch_size_chars", 0),
            ftp_success=ev.get("ftp_success", 0),
            ftp_failure=ev.get("ftp_failure", 0),
            ptp_success=ev.get("ptp_success", 0),
            ptp_failure=ev.get("ptp_failure", 0),
        ))
    return entries


def _build_markdown(entries: list) -> str:
    lines = []
    lines.append("# SWE-Bench Fix Report\n")

    # === 1. Summary Table ===
    lines.append("## Overview\n")
    lines.append("| # | Instance ID | Repo | Difficulty | Time | Resolved | Patch Size | FTP | PTP |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for i, e in enumerate(entries, 1):
        status = ""
        if e.resolved is True:
            status = "Yes"
        elif e.resolved is False:
            status = "No"
        elif e.resolved is None:
            status = "Not Evaluated"

        ftp = f"{e.ftp_success}/{e.ftp_success + e.ftp_failure}" if (e.ftp_success + e.ftp_failure) > 0 else "—"
        ptp = f"{e.ptp_success}/{e.ptp_success + e.ptp_failure}" if (e.ptp_success + e.ptp_failure) > 0 else "—"

        lines.append(
            f"| {i} | {e.instance_id} | {e.repo} | {e.difficulty or '—'} | "
            f"{_format_time(e.wall_time_seconds)} | {status} | "
            f"{e.patch_size_chars} | {ftp} | {ptp} |"
        )
    lines.append("")

    # === 2. Summary Statistics ===
    lines.append("## Summary Statistics\n")
    total = len(entries)
    resolved = sum(1 for e in entries if e.resolved is True)
    not_resolved = sum(1 for e in entries if e.resolved is False)
    not_evaluated = sum(1 for e in entries if e.resolved is None)
    timed = [e.wall_time_seconds for e in entries if e.wall_time_seconds is not None]

    if timed:
        avg_t = sum(timed) / len(timed)
        sorted_t = sorted(timed)
        mid = len(sorted_t) // 2
        median_t = sorted_t[mid] if len(sorted_t) % 2 == 1 else (sorted_t[mid - 1] + sorted_t[mid]) / 2
        max_t = max(timed)
        min_t = min(timed)
        total_t = sum(timed)
    else:
        avg_t = median_t = max_t = min_t = total_t = 0

    lines.append(f"- **Total Issues**: {total}")
    lines.append(f"- **Resolved**: {resolved} ({resolved / total * 100:.0f}%)")
    lines.append(f"- **Unresolved**: {not_resolved}")
    lines.append(f"- **Not Evaluated**: {not_evaluated}")
    lines.append(f"- **Total Time**: {_format_time(total_t)}")
    lines.append(f"- **Avg Time**: {_format_time(avg_t)}")
    lines.append(f"- **Median Time**: {_format_time(median_t)}")
    lines.append(f"- **Fastest**: {_format_time(min_t)}")
    lines.append(f"- **Slowest**: {_format_time(max_t)}")
    lines.append("")

    # === 3. Failure Details ===
    failed = [e for e in entries if e.resolved is False or e.patch_applied is False]
    if failed:
        lines.append("## Unresolved Issues\n")
        for e in failed:
            lines.append(f"### {e.instance_id}\n")
            lines.append(f"- **Repo**: {e.repo}")
            lines.append(f"- **Difficulty**: {e.difficulty or '—'}")
            lines.append(f"- **Time**: {_format_time(e.wall_time_seconds)}")
            lines.append(f"- **Patch Applied**: {'Yes' if e.patch_applied else 'No'}")
            if e.ftp_success + e.ftp_failure > 0:
                lines.append(f"- **FAIL_TO_PASS**: {e.ftp_success} passed / {e.ftp_failure} failed")
            if e.ptp_success + e.ptp_failure > 0:
                lines.append(f"- **PASS_TO_PASS**: {e.ptp_success} passed / {e.ptp_failure} failed")
            lines.append("")

    # === 4. Difficulty Distribution ===
    diff_groups = {}
    for e in entries:
        d = e.difficulty or "Unknown"
        if d not in diff_groups:
            diff_groups[d] = []
        diff_groups[d].append(e)

    lines.append("## Difficulty Distribution\n")
    lines.append("| Difficulty | Count | Resolved | Rate | Avg Time |")
    lines.append("|---|---|---|---|---|")
    for d in sorted(diff_groups.keys()):
        group = diff_groups[d]
        count = len(group)
        r = sum(1 for e in group if e.resolved is True)
        rate = f"{r / count * 100:.0f}%" if count > 0 else "—"
        times = [e.wall_time_seconds for e in group if e.wall_time_seconds is not None]
        avg = _format_time(sum(times) / len(times)) if times else "N/A"
        lines.append(f"| {d} | {count} | {r}/{count} | {rate} | {avg} |")
    lines.append("")

    return "\n".join(lines)


def main():
    entries = build_entries()
    md = _build_markdown(entries)

    output_path = os.path.join(BASE_DIR, "report_run.md")
    with open(output_path, "w") as f:
        f.write(md)
    print(f"Report saved to {output_path}")


if __name__ == "__main__":
    main()
