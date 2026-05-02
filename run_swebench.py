#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import shutil
import time
from pathlib import Path


WORK_DIR    = Path.home() / "swebench_automation" / "repos"   
ISSUES_FILE = WORK_DIR.parent / "selected_issues.json"        
PREDS_FILE  = WORK_DIR.parent / "preds.jsonl"                  
LOG_DIR     = WORK_DIR.parent / "claude_logs"                
TIMING_FILE  = WORK_DIR.parent / "timing_data.json"         


def log(msg):
    print(msg, flush=True)


def run_cmd(cmd, cwd=None, timeout=600):
    log("  Running: " + cmd[:80] + "...")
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

    # Step 1: git clone
    rc, out, err = run_cmd(
        "git clone --quiet " + repo_url + " " + repo_name,
        cwd=parent, timeout=120
    )
    if rc != 0:
        log("  Clone failed: " + err[:200])
        return False

    # Step 2: git checkout to the pre-bug commit
    rc, out, err = run_cmd("git checkout " + commit, cwd=target_dir, timeout=30)
    if rc != 0:
        log("  Checkout failed: " + err[:200])
        return False

    return True


def run_claude_fix(project_dir, problem_statement, instance_id):
    # Assemble prompt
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

    log_file = LOG_DIR / (instance_id + ".txt")

    args = [
        "claude", "--print",
        "--permission-mode", "bypassPermissions",  
        "--no-session-persistence",                
        "--effort", "medium",                       
        "--", prompt                              
    ]

    log("  Running: claude --print --permission-mode bypassPermissions ...")
    try:
        result = subprocess.run(
            args, cwd=project_dir,
            capture_output=True, text=True, timeout=1800
        )
        rc, out, err = result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = -1, "", "Command timed out"

    with open(log_file, "w") as f:
        f.write("Return code: " + str(rc) + "\n")
        f.write("STDOUT:\n" + out + "\n")
        f.write("STDERR:\n" + err + "\n")

    if rc != 0:
        log("  Claude returned non-zero exit code: " + str(rc))

    return rc == 0


def extract_patch(project_dir):
    rc, diff, err = run_cmd("git diff", cwd=project_dir, timeout=10)
    if rc == 0 and diff.strip():
        return diff.strip()
    return None


def process_issue(issue, idx, total):
    iid = issue["instance_id"]
    repo = issue["repo"]
    base_commit = issue["base_commit"]
    problem = issue["problem_statement"]

    log("")
    log("=" * 60)
    log("[{}/{}] Processing: {}".format(idx, total, iid))
    log("  Repo: " + repo)
    log("  Commit: " + base_commit[:10] + "...")

    safe_name = iid.replace("__", "-").replace("/", "-")
    project_dir = str(WORK_DIR / safe_name)
    repo_url = "https://github.com/" + repo + ".git"

    log("  Step 1: Cloning repo...")
    if not clone_and_checkout(repo_url, base_commit, project_dir):
        log("  FAILED to clone/checkout " + iid)
        return None, {
            "wall_time_seconds": 0,
            "exit_code": -2,
            "patch_size_chars": 0,
        }

    log("  Step 2: Running Claude Code...")
    start_time = time.time()
    success = run_claude_fix(project_dir, problem, iid)
    elapsed = time.time() - start_time
    if not success:
        log("  WARNING: Claude may have had issues for " + iid)

    log("  Step 3: Extracting patch...")
    patch = extract_patch(project_dir)
    if not patch:
        log("  WARNING: No patch generated for " + iid)
        patch = ""

    log("  Patch size: {} chars".format(len(patch)))
    log("  Elapsed: {:.1f}s".format(elapsed))

    timing_info = {
        "wall_time_seconds": round(elapsed, 1),
        "exit_code": 0 if success else -1,
        "patch_size_chars": len(patch),
    }

    return {
        "instance_id": iid,
        "model_name_or_path": "claude-code",
        "model_patch": patch,
    }, timing_info


def main():
    if not ISSUES_FILE.exists():
        log("Error: " + str(ISSUES_FILE) + " not found. Run select_issues.py first.")
        sys.exit(1)

    with open(ISSUES_FILE) as f:
        issues = json.load(f)

    log("Loaded {} issues to process".format(len(issues)))

    WORK_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)

    predictions = []
    for idx, issue in enumerate(issues, 1):
        pred = process_issue(issue, idx, len(issues))
        if pred:
            predictions.append(pred)

    with open(PREDS_FILE, "w") as f:
        for pred in predictions:
            f.write(json.dumps(pred) + "\n")

    log("")
    log("=" * 60)
    log("Done! Saved {} predictions to {}".format(len(predictions), PREDS_FILE))

    for pred in predictions:
        iid = pred["instance_id"]
        patch_len = len(pred["model_patch"])
        status = "OK" if patch_len > 0 else "EMPTY PATCH"
        log("  {}  {} ({} chars)".format(iid.ljust(45), status, patch_len))


if __name__ == "__main__":
    main()
