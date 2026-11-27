"""
Download the GitHub Actions logs of the F2 pre-check runs (MSR 2027 revision, F6 step 1a).

For every valid case of an F2 CSV (default: the Haiku memory/calibration run, which has the
pre-check of all 78 cases) the script reads pre_ci_run_id, lists the jobs of that run and, for
each failed job, downloads its log and keeps the section of the failed step (from its
"##[group]Run" header to the next step), timestamps and ANSI codes removed. Read-only: only GET
requests; nothing is pushed, no run is triggered.

Output (--out, default experiments/results/f2_rerun/precheck_logs):
  <case_id>__<job_id>.log   failed-step section of the job log
  index.json                case_id, category, run_id, run_url, pre_ci_sha, job_id, job_name,
                            failed_steps, error_lines (##[error] and typical error lines)

The token is read from --env (default .env in the current directory, key GITHUB_TOKEN) and
never written anywhere. Standalone (requests + python-dotenv): it can be run from any branch,
e.g. extracted with `git show origin/msr-revision:experiments/fetch_precheck_logs.py`.

Usage:
  python experiments/fetch_precheck_logs.py \
      --csv experiments/results/f2_rerun/benchmark_20261126_004827_anthropic_haiku_memory_failstate.csv
"""
import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

import requests
from dotenv import dotenv_values

DEFAULT_CSV = ("experiments/results/f2_rerun/"
               "benchmark_20261126_004827_anthropic_haiku_memory_failstate.csv")
DEFAULT_OUT = "experiments/results/f2_rerun/precheck_logs"
API = "https://api.github.com"
TS_RE = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
ERROR_RE = re.compile(r"##\[error\]|\bERROR\b|Error:|error:|FAILED|^E\s{2,}|Traceback|"
                      r"No matching distribution|Could not find a version|ResolutionImpossible|"
                      r"conflict|Invalid|invalid|not found|Not Found")
MAX_LINES = 4000


def clean_lines(text: str) -> list:
    return [ANSI_RE.sub("", TS_RE.sub("", line)) for line in text.splitlines()]


def failed_step_section(lines: list) -> list:
    """Lines of the step that contains the first ##[error] (the whole log if none)."""
    first_err = next((i for i, l in enumerate(lines) if l.startswith("##[error]")), None)
    if first_err is None:
        return lines
    start = max((i for i in range(first_err + 1) if lines[i].startswith("##[group]Run ")),
                default=0)
    end = len(lines)
    for i in range(first_err + 1, len(lines)):
        if lines[i].startswith("##[group]Run ") or lines[i].startswith("Post job cleanup"):
            end = i
            break
    section = lines[start:end]
    if len(section) > MAX_LINES:
        head = section[:200]
        tail = section[-(MAX_LINES - 200):]
        section = head + [f"[... {len(section) - MAX_LINES} lines omitted by fetch_precheck_logs ...]"] + tail
    return section


def error_lines(section: list, limit: int = 40) -> list:
    out = [l.strip() for l in section if ERROR_RE.search(l)]
    return out[:limit]


def get(session, url, **kw):
    for attempt in range(5):
        r = session.get(url, timeout=60, **kw)
        if r.status_code in (502, 503, 504) or (r.status_code == 403 and
                                                r.headers.get("X-RateLimit-Remaining") == "0"):
            reset = int(r.headers.get("X-RateLimit-Reset", time.time() + 30))
            time.sleep(min(max(reset - time.time(), 5), 120) if r.status_code == 403 else 5 * (attempt + 1))
            continue
        return r
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default=DEFAULT_CSV)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--env", default=".env")
    ap.add_argument("--repo", default=None, help="owner/name (default: GITHUB_REPO in --env)")
    ap.add_argument("--cases", nargs="*", default=None, help="restrict to these case ids")
    args = ap.parse_args(argv)

    env = dotenv_values(args.env)
    token = (env.get("GITHUB_TOKEN") or "").strip()
    repo = args.repo or (env.get("GITHUB_REPO") or "").strip()
    if not token or not repo:
        print(f"GITHUB_TOKEN / GITHUB_REPO missing in {args.env}", file=sys.stderr)
        return 2
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                      "X-GitHub-Api-Version": "2022-11-28"})
    who = s.get(f"{API}/repos/{repo}", timeout=60)
    if who.status_code != 200:
        print(f"cannot read {repo}: HTTP {who.status_code} {who.json().get('message')}", file=sys.stderr)
        return 2

    csv.field_size_limit(10 ** 9)
    rows = [r for r in csv.DictReader(open(args.csv, encoding="utf-8"))
            if r.get("valid_case") == "1" and r.get("pre_ci_run_id")]
    if args.cases:
        rows = [r for r in rows if r["error_id"] in set(args.cases)]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index, problems = [], []
    for r in rows:
        case, run_id = r["error_id"], r["pre_ci_run_id"]
        jr = get(s, f"{API}/repos/{repo}/actions/runs/{run_id}/jobs")
        if jr.status_code != 200:
            problems.append(f"{case}: jobs HTTP {jr.status_code}")
            continue
        failed = [j for j in jr.json().get("jobs", []) if j.get("conclusion") == "failure"]
        if not failed:
            problems.append(f"{case}: no failed job in run {run_id}")
        for j in failed:
            lr = get(s, f"{API}/repos/{repo}/actions/jobs/{j['id']}/logs")
            if lr.status_code != 200:
                problems.append(f"{case}: log job {j['id']} HTTP {lr.status_code}")
                continue
            section = failed_step_section(clean_lines(lr.text))
            name = f"{case}__{j['id']}.log"
            (out / name).write_text("\n".join(section) + "\n", encoding="utf-8")
            index.append({
                "case_id": case, "category": r["category"], "run_id": run_id,
                "run_url": f"https://github.com/{repo}/actions/runs/{run_id}",
                "pre_ci_sha": r.get("pre_ci_sha", ""), "job_id": j["id"], "job_name": j["name"],
                "failed_steps": [st["name"] for st in j.get("steps", []) if st.get("conclusion") == "failure"],
                "log_file": name, "error_lines": error_lines(section),
            })
        print(f"{case}: {len(failed)} failed job(s)", flush=True)
    (out / "index.json").write_text(json.dumps({"source_csv": Path(args.csv).name, "repo": repo,
                                                "cases": index, "problems": problems},
                                               indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(index)} logs for {len({e['case_id'] for e in index})} cases -> {out}; problems: {len(problems)}")
    for p in problems:
        print("  " + p)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
