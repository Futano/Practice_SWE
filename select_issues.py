#!/usr/bin/env python3
from datasets import load_dataset
from collections import defaultdict
import json


ALLOWED_DIFFICULTIES = {"<15 min fix", "15 min - 1 hour"}
MAX_MEDIUM = 3


def _round_robin_select(repo_lists, max_per_repo, target_count):
    """轮询从各项目中选取 issue，每个项目最多 max_per_repo 个，选满 target_count 个为止。"""
    selected = []
    repo_idx = {repo: 0 for repo in repo_lists}
    changed = True
    while changed and len(selected) < target_count:
        changed = False
        for repo in sorted(repo_lists.keys()):
            if len(selected) >= target_count:
                break
            if repo_idx[repo] >= min(len(repo_lists[repo]), max_per_repo):
                continue
            item = repo_lists[repo][repo_idx[repo]]
            selected.append(item)
            repo_idx[repo] += 1
            changed = True
    return selected


def _format_entry(item):
    return {
        "instance_id": item["instance_id"],
        "repo": item["repo"],
        "base_commit": item["base_commit"],
        "problem_statement": item["problem_statement"],
        "hints_text": item.get("hints_text", ""),
        "version": item.get("version", ""),
        "FAIL_TO_PASS": item.get("FAIL_TO_PASS", ""),
        "PASS_TO_PASS": item.get("PASS_TO_PASS", ""),
    }


def select_issues(output_path="selected_issues.json", max_issues=21):
    print("Loading SWE-bench Verified dataset...")
    ds = load_dataset("princeton-nlp/SWE-bench_Verified", split="test", trust_remote_code=True)
    print(f"Total instances: {len(ds)}")

    # Group by project and difficulty
    repo_simple = defaultdict(list)   # <15 min fix
    repo_medium = defaultdict(list)   # 15 min - 1 hour
    for item in ds:
        difficulty = item.get("difficulty")
        if difficulty not in ALLOWED_DIFFICULTIES:
            continue
        repo = item["repo"]
        if difficulty == "<15 min fix":
            repo_simple[repo].append(item)
        else:
            repo_medium[repo].append(item)

    # Step 1: select simple issues, max 2 per repo
    simple_count = max_issues - MAX_MEDIUM
    selected_simple = _round_robin_select(
        repo_simple, max_per_repo=2, target_count=simple_count
    )

    # Step 2: select medium issues, max 1 per repo
    medium_count = max_issues - len(selected_simple)
    selected_medium = _round_robin_select(
        repo_medium, max_per_repo=1, target_count=medium_count
    )

    selected = [_format_entry(item) for item in selected_simple] + \
               [_format_entry(item) for item in selected_medium]

    # Print statistics
    print(f"\nSelected {len(selected)} issues:")
    for s in selected:
        iid = s["instance_id"]
        repo = s["repo"]
        prob = s["problem_statement"][:120].replace("\n", " ")
        print(f"  {iid:45s}  ({repo})")
        print(f"    {prob}...")

    with open(output_path, "w") as f:
        json.dump(selected, f, indent=2, ensure_ascii=False)
    print(f"\nSaved to {output_path}")
    return selected


if __name__ == "__main__":
    select_issues()
