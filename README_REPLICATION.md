# Replication package — DRAFT (MSR 2027 revision)

> Draft for the author response. Items marked **[TODO]** are not in the package yet.
> Nothing here has been published.

This package replicates the evaluation of *A Multi-Agent LLM System for Self-Healing CI/CD
Pipelines with Progressive Escalation*: both the submitted results (September 2026 run) and the
corrected benchmark used in the revision (November 2026 runs).

## 1. Frozen revisions

"Code" is the commit the results branch was created on; for F2 it is also recorded in
`code_fingerprint.txt`. **[TODO]** confirm the launch commit of the router dry-run and of A3 from
their runner logs.

| Run | What | Code | Results branch |
|---|---|---|---|
| Submitted paper (8–10 Sep 2026) | 150 cases, 6 models, with and without memory | `68a3924` plus the local changes of the evaluation machine, committed later as `41254b7` (read-only memory flag `--readonly-memory` / `skip_memory_save`, 4k-context Ollama tags); `requirements.txt` of `41254b7` holds residue of an interrupted run and is not part of the evaluated state | `results-sept-paper` @ `a86ef57` (result files only; the branch starts from `d03d996`, so check out the code revision separately) |
| Router dry-run (12 Nov) | leakage control, Router only | `e75dd89` | `results-router-dryrun` |
| A3 (14–16 Nov) | memory ablation, old protocol, opaque commit id, case_id filter, English prompts | `427511a` | `results-a3-rerun` |
| A2 (19 Nov) | test category, protocol B (red pre-check, fix on top of the failing state) | `ab49660` | `results-a2-test-rerun` |
| Failing-state verification (20 and 25 Nov) | dependency/config, no LLM | `b3c9367` / `750b1eb` | `results-verify-dep-config`, `-v2` |
| F2 (25–26 Nov) | corrected benchmark, 78 cases, `--failing-state` | `b51b1b5` | `results-f2-rerun` |
| Analysis (F6/F7) | correct-repair classification, final tables | **[TODO: release tag]** on `msr-revision` | — |

Proposed tag for the revision: **[TODO]** `msr2027-revision` on the final analysis commit.

## 2. Layout

```
README_REPLICATION.md
code/                      repository tree at the release tag (agent/, experiments/, src/, app/, tests/,
                           .github/workflows/ci.yml, requirements.txt = the clean CI requirements)
benchmark/
  dataset.py               150 cases (English), with context_requirements for the 4 D1 cases
  excluded_cases.json      84 exclusions with group, reason and phase (F1: 72, F6: 12)
  reference_states.json    clean reference file per dependency/config case (30)
  CHANGELOG_DATASET.md     every change to the cases since the submission
results/
  sept_paper/              the 12 CSV + 12 JSON of the submitted run
  sept_paper/unused/       an earlier complete Claude Haiku memory run (9 Sep, 13:20), not used in the paper
  router_dryrun/  a3_rerun/  a2_test_rerun/  verify_dep_config/  verify_dep_config_v2/
  f2_rerun/                per-model/arm CSV + JSON, runner logs, steps.tsv, code_fingerprint.txt,
                           store_after_calibration.tgz, precheck_logs/ (78 pre-check job logs + index.json)
  ab_dependency/           prompt-language A/B of the Dependency Agent (Mistral 17 Nov; Llama, Qwen3-Coder [TODO])
analysis/
  f2_corrections.json      two harness errors corrected from the logs (never model outcomes)
  repair_review.json       manual decisions (single annotator) + annotation/ (blind second annotation)
  repair_classification.json   class and correct/not for every CI-passing repair of F2/A2
  reports/                 markdown produced by f6_analysis.py and f7_analysis.py
environment/
  python.txt, pip-freeze.txt, ollama-list.txt, modelfiles/, runner.txt      [TODO: collect]
```

`data/episodic_memory/` (a ChromaDB store from August 2026, tracked in the repository) is **not**
part of the release: it predates every reported run and contains the real repository name.

## 3. Environment

- Evaluation machine: NVIDIA DGX Spark, Python 3.12 virtualenv, packages pinned in
  `project_requirements.txt` (anthropic 0.83.0, openai 2.23.0, langgraph 1.0.9, langchain-core 1.3.3,
  langchain-anthropic 1.3.4, langchain-openai 1.1.10, langchain-ollama 1.1.0, chromadb 1.5.8,
  PyGithub 2.8.1). **[TODO]** ship it as UTF-8 (the file in the repository is UTF-16).
- CI: GitHub Actions `ubuntu-latest` (Ubuntu 26.04 at the time of F2), `actions/setup-python@v5`
  with Python 3.11 (3.11.18 in the pre-check logs).
- Models (all at temperature 0, no seed):
  - Claude Haiku: `claude-haiku-4-5-20251001` (Anthropic API);
  - GPT-4o: `gpt-4o` alias (OpenAI API); the dated snapshot it resolved to is not recorded;
  - Ollama tags `qwen38-4k`, `qwen3coder-4k`, `llama31-4k`, `mistral-4k`, derived from `qwen3.8:27b`,
    `qwen3-coder:30b`, `llama3.1:8b`, `mistral:7b` with a 4096-token context.
    **[TODO]** digests, quantization and Modelfiles (`ollama list`, `ollama show --modelfile <tag>`).
- Episodic memory: ChromaDB `PersistentClient`, collection `ci_episodes`, cosine HNSW. Embeddings:
  OpenAI `text-embedding-3-small` when `OPENAI_API_KEY` is set (it is, on the evaluation machine),
  otherwise the ChromaDB default embedding. Retrieval at attempt 3: top-3, successful episodes of the
  same category, excluding the episode of the same `case_id` (since `d44d20e`).

## 4. Failing-state protocol, exclusions and denominators

- `--failing-state` (protocol B for every category): reset, case context, injection; the full
  failing state is committed on top of GitHub `main` on a `fix/ai-precheck-*` branch and its CI must
  be red; every repair attempt branches from that commit (`fix_base_sha`), so the CI of the fix sees
  the injected error. A pre-check that is not red is skipped and reported, never replaced.
- Exclusions (`excluded_cases.json`):
  - F1 (72): test cases whose error is injected outside the test file (11); dependency cases that pip
    installs, or whose log needs context the repository does not have (15); config injections that
    leave `ci.yml` unchanged or fail for another reason (46).
  - F6 (12): the CI of the failing state fails for a reason other than the one in `ci_logs`
    (checked on the pre-check job log, `precheck_logs/`), or the expected fix needs external context
    (private registry, credentials, `ci.yml` for a dependency case).
- Denominators: 150 (submission) → 78 (F2 run) → **66 main set** (26 dependency, 4 config, 36 test);
  59 = cases of the main set already valid in the original harness (middle column of the
  three-column table). One case (dep_042, Qwen3-Coder) stopped on a GitHub API error before an
  outcome existed and is dropped in both arms (`f2_corrections.json`); it is excluded in F6 anyway.

## 5. Running each condition

Order matters: `--no-memory` disables saving only; retrieval at attempt 3 still queries the store, so
the baseline must run on an empty store. The memory arm is: one calibration run that saves, then
read-only runs. The plain `--clean-memory` example of the main README saves episodes and is **not**
the protocol used here.

```bash
# 0. clean baseline (empty store, nothing saved), per model and category
python experiments/benchmark.py --provider anthropic --category dependency --failing-state --no-memory --clean-memory --output-dir OUT
python experiments/benchmark.py --provider ollama --ollama-model qwen38-4k --category config --failing-state --no-memory --output-dir OUT
#    tests: protocol B run of A2 (experiments/run_a2_test_rerun.sh)

# 1. calibration: Claude Haiku from an empty store, saves one episode per case (with case_id)
python experiments/benchmark.py --provider anthropic --failing-state --clean-memory --output-dir OUT
#    snapshot the store (results/f2_rerun/store_after_calibration.tgz)

# 2. memory arm: every other model read-only on the same store
python experiments/benchmark.py --provider openai --failing-state --readonly-memory --output-dir OUT
python experiments/benchmark.py --provider ollama --ollama-model llama31-4k --failing-state --readonly-memory --output-dir OUT
```

The unattended runner `experiments/run_f2_rerun.sh` does exactly this (preflight, store backups,
code-fingerprint check, resumable steps); its master log lists every command with its timestamp.
Other conditions: `experiments/run_a2_test_rerun.sh` (A2), `experiments/run_verify_dep_config.sh`
(failing-state verification, no LLM), `experiments/run_a3_rerun.sh` (A3),
`python experiments/router_dryrun.py` (Router leakage control),
`python experiments/ab_dependency_agent.py --model-id <id> --variants current italian --repeats 5`
(language A/B, no CI).

Analysis (no LLM, no network):

```bash
python experiments/f2_rerun_summary.py --dir results/f2_rerun --a2-dir results/a2_test_rerun
python experiments/f6_analysis.py --classify --report      # correct repair, final tables, sensitivity 78/71
python experiments/f7_analysis.py                          # escalation, model comparison, difficulty
```

## 6. Per-case records

Every CSV row (one case, one model, one arm) has:
- outcome: `final_status`, `success`, `fix_attempt`, `attempts_count`, `latency_sec`, `error_msg`;
- Router: `router_category`, `router_confidence`, `router_reasoning`;
- failing state: `pre_ci_status`, `pre_ci_sha`, `pre_ci_run_id`, `injected_files`;
- attempt history: `post_ci_attempts` (per attempt: branch, base SHA, fix commit SHA, run id,
  conclusion);
- repair: `agent_modified_file`, `agent_file_content` (final file), `reference_file`,
  `repair_matches_reference`; for tests `test_on_clean_source`, `assertions_preserved`;
- memory: `memory_hits`, `memory_active`.

The JSON next to each CSV has the same rows.
**[TODO]** export the per-attempt patches (`git show <commit_sha>` of every attempt) into
`results/*/patches/`, so that patches do not depend on access to the CI repository.

## 7. Memory: calibration cases, snapshot, overlap

- Calibration cases (F2): the 78 cases of the F2 run, Claude Haiku, 78 episodes (71 success, 7
  escalated), every episode with `case_id` (`results/f2_rerun/store_after_calibration.txt`,
  snapshot `.tgz`). The store did not change during the read-only runs (`steps.tsv`, master log).
- Overlap: calibration and evaluation use the same cases; retrieval excludes the episode with the
  same `case_id` (`agent/memory/episodic_store.py`, test `agent/tests/test_memory_exclusion.py`).
  **[TODO]** a script that, for each read-only row with `memory_hits > 0`, lists the retrievable
  episodes from the snapshot and checks that none has the row's `case_id`.
- Submitted run (September): the store is lost; the paper's memory arm allowed self-retrieval
  (no `case_id`), estimated in the response from the CSVs. The two Claude Haiku memory runs of
  9 Sep (`sept_paper/unused/` and the one in the paper) route all 150 cases identically and differ
  in outcome only on test_013, so the estimate does not depend on which of them filled the store.

## 8. Known limitations of the package

- One run per condition; at temperature 0 the run-to-run variability is −2…+3 cases out of 39 (A2).
- Hosted models (`gpt-4o` alias) and Ollama tags may resolve to different weights later.
- GitHub Actions keeps job logs for a limited time; the pre-check logs of F2 are archived in
  `precheck_logs/`; the logs of the fix runs are **[TODO]**.
- The benchmark depends on the state of PyPI (some cases reference package names that third
  parties may publish later).
