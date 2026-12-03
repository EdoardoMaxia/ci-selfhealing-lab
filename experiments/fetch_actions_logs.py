"""
Download the full GitHub Actions logs of the benchmark runs before they expire (MSR 2027 revision).

Read-only: only GET requests to the GitHub API (and to the log storage it redirects to);
nothing is pushed, no run is triggered or re-run, nothing is deleted.

Two ways to select runs, combinable:
  --created FROM..TO   every workflow run created in that UTC window (GitHub returns at most
                       1000 runs per query, so the window is split automatically until each
                       part has fewer); e.g. the September runs of the submitted paper:
                       2026-09-07T22:00:00Z..2026-09-10T21:59:59Z (8-10 Sep, Rome time)
  --targets FILE       the runs listed in a JSON file {"runs": {run_id: [meta, ...]}}, e.g.
                       experiments/actions_logs_targets_f2_a2.json (pre-check and fix runs of
                       every F2 and A2 CSV, with case, model, kind and attempt)
With both, the window only supplies the run metadata (cheaper than one request per run) and
only the target runs are downloaded, unless --all-in-window is given.

For every run the script downloads the run log archive (GET /actions/runs/{id}/logs, one API
request per run, every attempt of the run) and stores, for each job, the full job log as
plain text (timestamps kept). Plain text on purpose: the files stay readable and can be
anonymised by text substitution.

Output (--out DIR):
  <run_id>__a<attempt>__<job>.log   full job log
  index.jsonl                       one line per run: GitHub metadata (name, event, branch,
                                    head_sha, conclusion, created_at, run_attempt, html_url),
                                    target metadata (case, model, kind, attempt), log files and
                                    status: ok | expired (HTTP 410) | not_found | error
The script resumes: runs already "ok", "expired" or "not_found" in index.jsonl are skipped
(--retry-not-found retries the 404s); runs recorded as "error" are retried. Network errors are
retried in place (8 tries); a run that still fails is recorded as "error" and the script goes on.
Exit code 0 when no run of this launch ended in "error".

The token is read from --env (default .env in the current directory, key GITHUB_TOKEN; repo
from GITHUB_REPO or --repo) and never written anywhere. Standalone (requests + python-dotenv).

Usage (from the repository root, on the machine that has the .env):
  python fetch_actions_logs.py --created 2026-09-07T22:00:00Z..2026-09-10T21:59:59Z \
      --out ~/actions_logs/sept_2026 --list-only        # count first (a few requests)
  python fetch_actions_logs.py --created 2026-09-07T22:00:00Z..2026-09-10T21:59:59Z \
      --out ~/actions_logs/sept_2026
  python fetch_actions_logs.py --targets actions_logs_targets_f2_a2.json \
      --created 2026-11-19T00:00:00Z..2026-11-19T23:59:59Z \
      --created 2026-11-25T00:00:00Z..2026-11-26T23:59:59Z --out ~/actions_logs/f2_a2
"""
import argparse
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.github.com"
RUN_FIELDS = ("id", "name", "display_title", "event", "status", "conclusion", "head_branch",
              "head_sha", "run_number", "run_attempt", "created_at", "updated_at",
              "run_started_at", "html_url", "workflow_id", "path")
MAX_PER_QUERY = 1000


# --------------------------------------------------------------------------- pure helpers

def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def fmt_ts(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_window(w: str):
    a, b = w.split("..")
    return parse_ts(a), parse_ts(b)


def split_window(start: datetime, end: datetime):
    """Two halves of [start, end], second-aligned and not overlapping."""
    mid = (start + (end - start) / 2).replace(microsecond=0)
    return (start, mid), (datetime.fromtimestamp(mid.timestamp() + 1, tz=timezone.utc), end)


def safe_name(s: str, limit: int = 80) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_")
    return (s or "job")[:limit]


def job_logs_from_zip(data: bytes) -> dict:
    """{job_name: full log text} from a run log archive.

    The archive has one top-level "<n>_<job>.txt" per job with the whole job log, and a folder
    per job with one file per step. The top-level files are used; for a job that only has the
    folder, its step files are joined in step order."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = [n for n in zf.namelist() if not n.endswith("/")]
    top = [n for n in names if "/" not in n and n.endswith(".txt")]
    out = {}

    def text(n):
        return zf.read(n).decode("utf-8", errors="replace").lstrip("﻿")

    for n in sorted(top):
        job = re.sub(r"^\d+_", "", n[:-4])
        out[job] = text(n)
    folders = {}
    for n in names:
        if "/" in n and n.endswith(".txt"):
            folder, fname = n.split("/", 1)
            folders.setdefault(folder, []).append(n)
    for folder, files in folders.items():
        job = re.sub(r"^\d+_", "", folder)
        if job in out:
            continue

        def step_no(n):
            m = re.match(r"(\d+)_", n.split("/", 1)[1])
            return int(m.group(1)) if m else 10 ** 6

        out[job] = "".join(text(n) if text(n).endswith("\n") else text(n) + "\n"
                           for n in sorted(files, key=step_no))
    return out


def load_index(path: Path) -> dict:
    done = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                e = json.loads(line)
                done[str(e["run_id"])] = e
    return done


# --------------------------------------------------------------------------- GitHub client

class Client:
    def __init__(self, session, repo, min_remaining=50):
        self.s, self.repo, self.min_remaining = session, repo, min_remaining
        self.requests = 0

    def get(self, url, **kw):
        """GET with retries: rate limits, 5xx, and network errors (e.g. a log archive cut off while it
        downloads from the storage GitHub redirects to). After 8 failed tries the last error is raised."""
        import requests
        r = None
        for attempt in range(8):
            try:
                r = self.s.get(url, timeout=120, **kw)
            except requests.exceptions.RequestException as e:
                self.requests += 1
                wait = 10 * (attempt + 1)
                print(f"  network error ({type(e).__name__}): retry {attempt + 1}/8 in {wait} s", flush=True)
                if attempt == 7:
                    raise
                time.sleep(wait)
                continue
            self.requests += 1
            remaining = r.headers.get("X-RateLimit-Remaining")
            reset = int(r.headers.get("X-RateLimit-Reset", "0") or 0)
            if r.status_code in (403, 429) and (remaining == "0" or "rate limit" in r.text.lower()):
                wait = int(r.headers.get("Retry-After", "0") or 0) or max(reset - time.time(), 0) + 5
                wait = min(max(wait, 30), 3700)
                print(f"  rate limit: waiting {int(wait)} s", flush=True)
                time.sleep(wait)
                continue
            if r.status_code in (500, 502, 503, 504):
                time.sleep(5 * (attempt + 1))
                continue
            if remaining is not None and int(remaining) < self.min_remaining and reset:
                wait = max(reset - time.time(), 0) + 5
                print(f"  {remaining} API requests left: waiting {int(wait)} s for the reset", flush=True)
                time.sleep(min(wait, 3700))
            return r
        return r

    def list_runs(self, start: datetime, end: datetime) -> list:
        """Every run created in [start, end]; splits the window while GitHub caps the result."""
        url = f"{API}/repos/{self.repo}/actions/runs"
        q = {"created": f"{fmt_ts(start)}..{fmt_ts(end)}", "per_page": 100, "page": 1}
        r = self.get(url, params=q)
        r.raise_for_status()
        total = r.json().get("total_count", 0)
        if total >= MAX_PER_QUERY and (end - start).total_seconds() > 60:
            a, b = split_window(start, end)
            return self.list_runs(*a) + self.list_runs(*b)
        runs = r.json().get("workflow_runs", [])
        while len(runs) < total:
            q["page"] += 1
            r = self.get(url, params=q)
            r.raise_for_status()
            page = r.json().get("workflow_runs", [])
            if not page:
                break
            runs += page
        return runs

    def run(self, run_id):
        r = self.get(f"{API}/repos/{self.repo}/actions/runs/{run_id}")
        return r.json() if r.status_code == 200 else {"id": int(run_id), "_status": r.status_code}

    def run_logs(self, run_id, attempt):
        return self.get(f"{API}/repos/{self.repo}/actions/runs/{run_id}/attempts/{attempt}/logs")


# --------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--created", action="append", default=[], help="UTC window FROM..TO (repeatable)")
    ap.add_argument("--targets", default=None, help="JSON file {'runs': {run_id: [meta, ...]}}")
    ap.add_argument("--all-in-window", action="store_true",
                    help="with --targets, download every run of the windows, not only the targets")
    ap.add_argument("--out", required=True)
    ap.add_argument("--env", default=".env")
    ap.add_argument("--repo", default=None, help="owner/name (default: GITHUB_REPO in --env)")
    ap.add_argument("--list-only", action="store_true", help="list and count the runs, download nothing")
    ap.add_argument("--retry-not-found", action="store_true",
                    help="retry the runs recorded as not_found (HTTP 404 on the log archive); by default a 404 is final")
    args = ap.parse_args(argv)
    if not args.created and not args.targets:
        ap.error("give --created and/or --targets")

    import requests
    from dotenv import dotenv_values

    env = dotenv_values(args.env)
    token = (env.get("GITHUB_TOKEN") or "").strip()
    repo = args.repo or (env.get("GITHUB_REPO") or "").strip()
    if not token or not repo:
        print(f"GITHUB_TOKEN / GITHUB_REPO missing in {args.env}", file=sys.stderr)
        return 2
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                      "X-GitHub-Api-Version": "2022-11-28"})
    gh = Client(s, repo)
    probe = gh.get(f"{API}/repos/{repo}")
    if probe.status_code != 200:
        print(f"cannot read {repo}: HTTP {probe.status_code}", file=sys.stderr)
        return 2

    targets = {}
    if args.targets:
        targets = {str(k): v for k, v in json.load(open(args.targets, encoding="utf-8"))["runs"].items()}
    listed = {}
    for w in args.created:
        start, end = parse_window(w)
        runs = gh.list_runs(start, end)
        for run in runs:
            listed[str(run["id"])] = run
        print(f"window {w}: {len(runs)} runs", flush=True)

    if targets and not args.all_in_window:
        selected = sorted(targets, key=int)
    else:
        selected = sorted(set(listed) | set(targets), key=int)
    missing_meta = [r for r in selected if r not in listed]
    print(f"selected {len(selected)} runs ({len(selected) - len(missing_meta)} with metadata from the "
          f"listing, {len(missing_meta)} to look up one by one)", flush=True)

    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    index_path = out / "index.jsonl"
    done = load_index(index_path)
    final = ("ok", "expired") if args.retry_not_found else ("ok", "expired", "not_found")
    todo = [r for r in selected if done.get(r, {}).get("status") not in final]
    print(f"already done: {len(selected) - len(todo)}; to download: {len(todo)}", flush=True)
    if args.list_only:
        by_day = {}
        for r in selected:
            day = (listed.get(r) or {}).get("created_at", "????-??-??")[:10]
            by_day[day] = by_day.get(day, 0) + 1
        for day in sorted(by_day):
            print(f"  {day}: {by_day[day]} runs")
        print(f"API requests used: {gh.requests}")
        return 0

    counts = {"ok": 0, "expired": 0, "not_found": 0, "error": 0}
    t0 = time.time()
    with open(index_path, "a", encoding="utf-8") as idx:
        for i, run_id in enumerate(todo, 1):
            try:
                meta = listed.get(run_id) or gh.run(run_id)
            except Exception as e:                      # network still failing after the retries
                meta = {"id": int(run_id), "_status": 0, "_error": f"{type(e).__name__}: {e}"[:300]}
            entry = {"run_id": int(run_id), **{k: meta.get(k) for k in RUN_FIELDS if k != "id"},
                     "targets": targets.get(run_id, []), "logs": [], "status": "ok", "http": []}
            if meta.get("_error"):
                entry["status"], entry["error"] = "error", meta["_error"]
            elif meta.get("_status"):
                entry["status"] = "not_found" if meta["_status"] == 404 else "error"
                entry["http"].append(meta["_status"])
            else:
                for attempt in range(1, int(meta.get("run_attempt") or 1) + 1):
                    try:
                        r = gh.run_logs(run_id, attempt)
                    except Exception as e:              # recorded as error and retried on the next launch
                        entry["status"], entry["error"] = "error", f"{type(e).__name__}: {e}"[:300]
                        continue
                    entry["http"].append(r.status_code)
                    if r.status_code == 410:
                        entry["status"] = "expired"
                        continue
                    if r.status_code == 404:
                        entry["status"] = "not_found"
                        continue
                    if r.status_code != 200:
                        entry["status"] = "error"
                        continue
                    try:
                        jobs = job_logs_from_zip(r.content)
                    except zipfile.BadZipFile:
                        entry["status"] = "error"
                        continue
                    for job, text in jobs.items():
                        name = f"{run_id}__a{attempt}__{safe_name(job)}.log"
                        (out / name).write_text(text, encoding="utf-8")
                        entry["logs"].append({"attempt": attempt, "job": job, "file": name,
                                              "bytes": len(text.encode("utf-8"))})
                if entry["status"] == "ok" and not entry["logs"]:
                    entry["status"] = "error"
            counts[entry["status"]] += 1
            idx.write(json.dumps(entry, ensure_ascii=False) + "\n")
            idx.flush()
            if i % 50 == 0 or i == len(todo):
                rate = i / max(time.time() - t0, 1) * 3600
                print(f"{i}/{len(todo)} runs  {counts}  ~{int(rate)} runs/h  API requests {gh.requests}",
                      flush=True)
    print(f"done -> {out}: {counts}")
    return 0 if counts["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
