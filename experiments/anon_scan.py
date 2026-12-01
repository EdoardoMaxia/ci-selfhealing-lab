"""
Read-only anonymization scan of what a replication package would publish (MSR 2027 revision, F7.8b).
Scans the files of git trees (default: msr-revision and the results branches) and, optionally, local
folders; prints, per pattern, the number of matches and the files. Changes nothing.

Usage:
  python experiments/anon_scan.py --refs msr-revision github/results-f2-rerun ... [--dirs DIR ...] [--files-max 15]
"""
import argparse
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

PATTERNS = {
    "nome / cognome (Edoardo, Maxia)": re.compile(rb"(?i)\bedoardo\b|maxia"),
    "handle EdoardoMaxia": re.compile(rb"(?i)edoardomaxia"),
    "utente locale edosl": re.compile(rb"(?i)edosl"),
    "email (esclusi @pytest e example.*)": re.compile(rb"\b[A-Za-z0-9._%+-]+@(?!example\.)(?!pytest\.)[A-Za-z0-9-]+\.[A-Za-z]{2,}"),
    "URL del repo reale (github.com/<owner>/ci-selfhealing-lab)": re.compile(rb"(?i)github\.com[/:]EdoardoMaxia|EdoardoMaxia/ci-selfhealing-lab"),
    "nome del repo (ci-selfhealing-lab)": re.compile(rb"ci-selfhealing-lab"),
    "URL di run Actions": re.compile(rb"/actions/runs/\d+"),
    "URL di PR": re.compile(rb"/pull/\d+"),
    "token GitHub (ghp_/gho_/github_pat_)": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})"),
    "chiave API (sk-..., sk-ant-..., AKIA...)": re.compile(rb"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b"),
    "assegnazione di segreti (TOKEN=/API_KEY= con valore)": re.compile(rb"(?i)(?:token|api_key|secret)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{16,}"),
    "percorsi locali (/home/<utente> esclusi runner e dev, C:\\Users, /Users/, OneDrive, /sessions/)": re.compile(rb"/home/(?!runner\b|dev\b)[a-z][a-z0-9_-]*/|[Cc]:\\\\?Users|/Users/[A-Za-z]|OneDrive|/sessions/"),
}


def tree_files(ref):
    out = subprocess.run(["git", "ls-tree", "-r", "-z", ref], capture_output=True, check=True).stdout
    for entry in out.split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, typ, sha = meta.split()
        if typ == b"blob":
            yield path.decode("utf-8", "replace"), sha.decode()


def blob(sha):
    return subprocess.run(["git", "cat-file", "-p", sha], capture_output=True, check=True).stdout


def scan(items):
    counts, files = Counter(), defaultdict(Counter)
    for name, data in items:
        for label, rx in PATTERNS.items():
            n = len(rx.findall(data))
            if n:
                counts[label] += n
                files[label][name] += n
    return counts, files


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--refs", nargs="*", default=["msr-revision"])
    ap.add_argument("--dirs", nargs="*", default=[])
    ap.add_argument("--files-max", type=int, default=15)
    args = ap.parse_args()
    for ref in args.refs:
        items = ((p, blob(s)) for p, s in tree_files(ref))
        report(f"git {ref}", *scan(items), args.files_max)
    for d in args.dirs:
        items = ((str(p), p.read_bytes()) for p in Path(d).rglob("*") if p.is_file())
        report(f"cartella {d}", *scan(items), args.files_max)


def report(title, counts, files, k):
    print(f"\n### {title}\n")
    if not counts:
        print("nessuna occorrenza")
        return
    print("| Pattern | Occorrenze | File | File principali (occorrenze) |\n|---|---|---|---|")
    for label in PATTERNS:
        if counts[label]:
            top = ", ".join(f"`{f}` ({n})" for f, n in files[label].most_common(k))
            more = f" … +{len(files[label]) - k}" if len(files[label]) > k else ""
            print(f"| {label} | {counts[label]} | {len(files[label])} | {top}{more} |")


if __name__ == "__main__":
    sys.exit(main())
