import json
import os
import subprocess
import sys
import shutil
import time
from pathlib import Path

WORK_DIR    = Path.home() / "swebench_automation" / "repos"
TIMING_FILE = Path.home() / "swebench_automation" / "timing_data.json"
PREDS_FILE  = Path.home() / "swebench_automation" / "preds.jsonl"
LOG_DIR     = Path.home() / "swebench_automation" / "claude_logs"

TIMEOUT = 1800  


def log(msg):
    print(msg, flush=True)


def run_cmd(cmd, cwd=None, timeout=600):
    try:
        result = subprocess.run(
            cmd, shell=True, cwd=cwd,
            capture_output=True, text=True, timeout=timeout
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "Command timed out"


def clone_and_checkout(repo_url, commit, target_dir):
    if os.path.exists(target_dir):
        shutil.rmtree(target_dir)
    repo_name = os.path.basename(target_dir)
    parent = os.path.dirname(target_dir)
    rc, out, err = run_cmd(
        "git clone --quiet " + repo_url + " " + repo_name,
        cwd=parent, timeout=120
    )
    if rc != 0:
        log("  Clone failed: " + err[:200])
        return False
    rc, out, err = run_cmd("git checkout " + commit, cwd=target_dir, timeout=30)
    if rc != 0:
        log("  Checkout failed: " + err[:200])
        return False
    return True


def run_claude_fix(project_dir, problem_statement, instance_id):
    lines = [
        "You are working on a Python project to fix a bug. Here is the issue:",
        "",
        problem_statement,
        "",
        "Your task:",
        "1. First, understand the codebase structure. Explore the relevant files.",
        "2. Identify the root cause of the bug.",
        "3. Make the minimal fix to resolve the issue.",
        "4. If there are existing tests, run them to verify your fix works.",
        "5. Do NOT commit the changes. Just leave the modified files in the working directory.",
        "",
        "IMPORTANT: Make only the necessary changes. Keep the fix minimal and focused.",
    ]
    prompt = "\n".join(lines)

    log_file = LOG_DIR / (instance_id + "-rerun.txt")

    args = [
        "claude", "--print",
        "--permission-mode", "bypassPermissions",
        "--no-session-persistence",
        "--effort", "medium",
        "--", prompt
    ]

    log("  Running: claude --print --permission-mode bypassPermissions --effort medium ...")
    log("  Timeout: {}s ({} min)".format(TIMEOUT, TIMEOUT // 60))
    try:
        result = subprocess.run(
            args, cwd=project_dir,
            capture_output=True, text=True, timeout=TIMEOUT
        )
        rc, out, err = result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = -1, "", "Command timed out"

    with open(log_file, "w") as f:
        f.write("Return code: " + str(rc) + "\n")
        f.write("STDOUT:\n" + out + "\n")
        f.write("STDERR:\n" + err + "\n")

    if rc != 0:
        log("  WARNING: Claude returned non-zero exit code: " + str(rc))

    return rc == 0


def extract_patch(project_dir):
    rc, diff, err = run_cmd("git diff", cwd=project_dir, timeout=10)
    if rc == 0 and diff.strip():
        return diff.strip()
    return None


def main():
    with open(TIMING_FILE) as f:
        timing = json.load(f)

    # Load selected_issues for metadata
    issues_file = Path.home() / "swebench_automation" / "selected_issues.json"
    with open(issues_file) as f:
        all_issues = {i["instance_id"]: i for i in json.load(f)}

    # Find timed-out issues
    timed_out = {iid: t for iid, t in timing.items() if t["exit_code"] != 0}
    if not timed_out:
        log("No timed-out issues found.")
        return

    log("Found {} timed-out issues to re-run:".format(len(timed_out)))
    for iid in sorted(timed_out.keys()):
        log("  {}  (was {:.1f}s, patch={})".format(
            iid, timed_out[iid]["wall_time_seconds"],
            timed_out[iid]["patch_size_chars"]))

    LOG_DIR.mkdir(exist_ok=True)

    # Load existing preds
    with open(PREDS_FILE) as f:
        preds = {}
        for line in f:
            d = json.loads(line)
            preds[d["instance_id"]] = d

    rerun_results = {}
    for idx, iid in enumerate(sorted(timed_out.keys()), 1):
        issue = all_issues[iid]
        log("")
        log("=" * 60)
        log("[{}/{}] Re-running: {}".format(idx, len(timed_out), iid))
        log("  Repo: " + issue["repo"])
        log("  Commit: " + issue["base_commit"][:10] + "...")

        safe_name = iid.replace("__", "-").replace("/", "-")
        project_dir = str(WORK_DIR / safe_name)
        repo_url = "https://github.com/" + issue["repo"] + ".git"

        log("  Step 1: Cloning repo...")
        if not clone_and_checkout(repo_url, issue["base_commit"], project_dir):
            log("  FAILED to clone/checkout " + iid)
            rerun_results[iid] = {"rerun": False, "reason": "clone_failed"}
            continue

        log("  Step 2: Running Claude Code ({} min timeout)...".format(TIMEOUT // 60))
        start_time = time.time()
        success = run_claude_fix(project_dir, issue["problem_statement"], iid)
        elapsed = time.time() - start_time
        log("  Elapsed: {:.1f}s".format(elapsed))

        log("  Step 3: Extracting patch...")
        patch = extract_patch(project_dir)
        if not patch:
            log("  WARNING: No patch generated")
            patch = ""

        log("  Patch size: {} chars".format(len(patch)))

        rerun_results[iid] = {
            "rerun": True,
            "exit_code": 0 if success else -1,
            "wall_time_seconds": round(elapsed, 1),
            "patch_size_chars": len(patch),
            "was_timeout": True,
        }

        # Update preds
        preds[iid] = {
            "instance_id": iid,
            "model_name_or_path": "claude-code",
            "model_patch": patch,
        }

        # Update timing
        timing[iid] = {
            "wall_time_seconds": round(elapsed, 1),
            "exit_code": 0 if success else -1,
            "patch_size_chars": len(patch),
        }

    # Save updated files
    with open(PREDS_FILE, "w") as f:
        for pred in preds.values():
            f.write(json.dumps(pred) + "\n")
    log("\nUpdated " + str(PREDS_FILE))

    with open(TIMING_FILE, "w") as f:
        json.dump(timing, f, indent=2)
    log("Updated " + str(TIMING_FILE))

    # Summary
    log("")
    log("=" * 60)
    log("Rerun Summary")
    for iid in sorted(rerun_results.keys()):
        r = rerun_results[iid]
        if not r.get("rerun"):
            log("  {}  SKIP ({})".format(iid, r.get("reason", "unknown")))
        else:
            status = "OK" if r["exit_code"] == 0 else "STILL TIMEOUT"
            log("  {}  {}  ({:.1f}s, {} chars)".format(
                iid, status, r["wall_time_seconds"], r["patch_size_chars"]))


if __name__ == "__main__":
    main()
