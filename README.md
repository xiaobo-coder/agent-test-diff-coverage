# Do Agent-Written Tests Test the Change? A Diff-Coverage Replication Study

Replication package for the paper *Do Agent-Written Tests Test the Change? A Diff-Coverage Replication Study* (Xiaobo Chen, 2026).

The study measures how much of a coding agent's pull request (PR) its own tests execute. It samples Python PRs by
Claude Code, Cursor, Devin and Codex from the public AIDev dataset, plus merged human PRs from the same repositories,
runs each PR's test files and the full suite at the PR head inside Docker with one coverage context per test function,
and reports diff coverage of the changed function-body statements. It replicates and extends two earlier studies of
diff coverage in AIDev PRs (Dipongkor et al., ICSME 2026; Alves and Teixeira, MSR 2026).

Headline: among 104 agent PRs whose tests run offline, the PR's own tests execute a median of 55.8% of the changed
function-body statements; in 11 PRs the tests pass while none of the change runs.

## Contents

| Path | What it is |
|---|---|
| `code/reproduce.py` | Recomputes the headline numbers from the released results and checks them (standard library only). |
| `code/figures.py`, `code/make_tex.py`, `code/make_tex_rev.py` | Produce every figure and table of the paper from `results/`. |
| `code/frame.py`, `fetch.py`, `make_frozen.py`, `gitwork.py`, `common.py` | Sampling frame, repository fetch over public HTTPS, frozen job list. |
| `code/run.py`, `code/incontainer/`, `code/rerun.py`, `code/disk_guard.sh` | Execution harness: environments and test runs inside Docker; post hoc re-run with coverage plugins disabled. |
| `code/analyze.py`, `env_flags.py`, `zero_audit_facts.py`, `revision.py` | Analysis (planned and post hoc). |
| `docker/` | Recipes of the two base images (Python 3.12 and 3.13, pinned by digest; coverage.py 7.17.3). |
| `results/sample_frozen.json` | Frozen job list (495 jobs). SHA-256 `359507a649c8199806422fc0533800fb054b3aa562c9c2de99e2b08bd69c3faa`. |
| `results/sample_agent.json`, `results/frame_summary.json` | Agent sample and frame counts. |
| `results/analysis_final/` | Final analysis: `per_job.jsonl` (per-PR coverage metrics and stage), `per_statement.jsonl.gz` (per changed statement: file, line, scope, kind, executed by own / new / suite tests; no source text), `analysis.json`, `revision.json`, `env_flags.json`. |
| `results/analysis_original/`, `results/analysis_fix1/` | Per-PR metrics before and after the coverage-plugin re-run (used for the deviation numbers). |
| `results/zero_audit_labels.json` | Label and reason for every PR whose tests ran none of the change. |
| `MANIFEST.sha256` | SHA-256 of every file. |

No third-party source code, clones, environments or raw test logs are included. Repositories are public and
identified by URL and commit in `results/sample_frozen.json`. The public copy is minimal: per job it keeps ids, repo, PR number, base/head commits, state and date. It omits the changed-line lists (regenerate them with `code/make_frozen.py` from AIDev and the public repositories) and commit-author names; the original's SHA-256 is 9b5357d294674acff9c12a9037749440e1659216c2485cd06681444606fcb090.

## 1. Check the numbers (about one second)

```sh
python3 -I code/reproduce.py
```

It verifies the hash of the frozen job list and recomputes, from the per-PR and per-statement results, the RQ1
coverage summaries per author group and agent, the audit counts, the prior-study definitions (including PRs whose
tests did not pass), the plugin re-run counts and the RQ3 per-PR shares by statement kind. It prints
`all checks passed` and exits with 0.

## 2. Regenerate figures and tables

Needs Python 3.10+ with `numpy`, `scipy` and `matplotlib` (see `requirements.txt`).

```sh
mkdir -p out/fig
python -I code/figures.py results/analysis_final out/fig
python -I code/make_tex.py results results/analysis_final out
python -I code/make_tex_rev.py results/analysis_final results/analysis_fix1 results/analysis_original out
```

The `.tex` files written to `out/` are the paper's tables and number macros. Figures use Arial if it is installed.

## 3. Re-run the study from scratch (days of compute)

Repository code runs only inside Docker containers: two CPUs, 3 GB memory, non-root, all capabilities dropped. The
network is on only for the dependency-install step; every test run uses `--network none`. Plan for about 200 GB of
disk for clones and environments.

1. Data: download the AIDev parquet files (`pull_request`, `repository`, `pr_commit_details`, `pr_commits`) from
   <https://huggingface.co/datasets/hao-li/AIDev> into a folder and set `AIDEV_DIR` to it.
2. Frame and sample: `python -I code/frame.py $AIDEV_DIR results`
3. Fetch repositories (public git over HTTPS, no token): `python -I code/fetch.py results DATA_DIR`
4. Frozen job list: `python -I code/make_frozen.py results DATA_DIR results/sample_frozen.json`
5. Images: `docker build -f docker/Dockerfile.py312 -t n4-base:a2-py312 docker` and the same for `py313`.
6. Run (two workers): `python -I code/run.py results/sample_frozen.json DATA_DIR RUN_DIR w0` (and `w1`). `run.py`
   keeps the time box of the original run in `STOP`; set it to a future time first. Optional: `code/disk_guard.sh`.
7. Analysis: `python -I code/analyze.py results/sample_frozen.json RUN_DIR DATA_DIR results/analysis`, then
   `code/env_flags.py` and `code/rerun.py` (jobs with `--cov` or `-n` in their pytest options, re-run with the
   plugins disabled), then `analyze.py` again with `DC_OVERRIDE=<rerun dir>` and
   `DC_EXCLUDE=results/zero_audit_labels.json`, and `code/revision.py` for the post hoc analyses.

Dependency resolution is pinned to package releases uploaded before each PR head, but package indexes and
repositories change; a re-run will not match byte for byte.

## Audit labels

The labels in `results/zero_audit_labels.json` (genuine, environment, measurement, uncertain) were proposed by an AI
coding assistant from logged evidence (test outcomes, error messages, import references, measured files), not by
independent human raters. Environment and measurement cases are excluded from the analyses. The underlying facts
file is not released because it contains test output of third-party code.

## Data source and licenses

- Code (`.py`, `.sh`, Dockerfiles): MIT License, see `LICENSE`.
- Derived data and documentation (`results/`, Markdown): CC BY 4.0, see `LICENSE-DATA`.
- The PR data come from AIDev (CC BY 4.0). Please also cite it: Li H, Zhang H, Hassan AE. The Rise of AI Teammates in
  Software Engineering (SE) 3.0: How Autonomous Coding Agents Are Reshaping Software Engineering. arXiv:2507.15003,
  2025.

## Citation

See `CITATION.cff`.
