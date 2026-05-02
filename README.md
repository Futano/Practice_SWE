# SWE-Bench Verified — Local Automated Repair System

An automated pipeline that selects issues from the SWE-Bench Verified dataset, uses Qwen 3.6 via Ollama with Claude Code as the agent interface to fix them, and validates patches with the official SWE-bench evaluation harness.

## Prerequisites

- **Python 3.10+**
- **Claude Code**
- **Docker** (required by the evaluation harness)
- **swebench** — install via `pip install swebench`
- **datasets** — install via `pip install datasets`

## File Overview

| File | Description |
|---|---|
| `select_issues.py` | Selects issues from the SWE-bench Verified dataset by difficulty and repository using a round-robin strategy. Outputs `selected_issues.json`. |
| `run_swebench.py` | Main pipeline: clones each repo, checks out the pre-bug commit, invokes Claude Code to fix the issue, and extracts the patch. Outputs `preds.jsonl` and `timing_data.json`. |
| `rerun_timeout_issues.py` | Re-runs issues that timed out during the initial execution with a longer timeout (30 min). Updates `preds.jsonl` and `timing_data.json` in place. |
| `generate_report.py` | Generates a markdown report from `selected_issues.json`, `timing_data.json`, and the evaluation results in `logs/run_evaluation/`. Outputs `report_run.md`. |
| `preds.jsonl` | Output file — one JSON object per line containing `(instance_id, model_patch)`. Compatible with the SWE-bench evaluation harness. |

## Usage

### Step 1 — Select Issues

```bash
python3 select_issues.py
```

This downloads the SWE-bench Verified dataset from HuggingFace and selects issues based on difficulty. Default: 21 issues (18 simple + 3 medium) 
Output: `selected_issues.json`.


### Step 2 — Run the Agent

```bash
python3 run_swebench.py
```

For each issue in `selected_issues.json`:
1. Clones the repository and checks out the pre-bug commit.
2. Invokes Claude Code with a structured prompt to fix the bug (5 min timeout per issue).
3. Extracts the git diff as a patch.
4. Saves predictions to `preds.jsonl` and timing data to `timing_data.json`.

### Step 3 — Re-run Timed-out Issues (Optional)

```bash
python3 rerun_timeout_issues.py
```

Identifies issues that timed out during Step 2 (exit code != 0), re-clones and re-executes them with a 30-minute timeout, then updates `preds.jsonl` and `timing_data.json`.

### Step 4 — Evaluate Patches

```bash
python3 -m swebench.harness.run_evaluation \
    -d princeton-nlp/SWE-bench_Verified \
    -p preds.jsonl \
    --max_workers 4 \
    --clean true \
    -id my_first_run
```

Applies each patch in a Docker-isolated environment and runs the test suite. Results are saved to `logs/run_evaluation/my_first_run/claude-code/<instance_id>/report.json`.

### Step 5 — Generate Report

```bash
python3 generate_report.py
```

Combines timing data and evaluation results into a markdown report saved as `report_run.md`.

