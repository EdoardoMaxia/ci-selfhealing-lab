"""
Check that a list of anonymization terms covers a git tree (MSR 2027 revision, replication package).

Simulates the term substitution of anonymous.4open.science on every text file of a git ref (as we
understand it: each term is matched case-insensitively between word boundaries, and a URL that
contains a term is masked as a whole), then searches the result for what could still identify the
authors: the raw terms as substrings, e-mail addresses, local home paths, tokens. Binary files are
not rewritten by the service, so they are listed separately, with any term found in their bytes or
inside .zip/.gz/.tgz archives. Read-only; the terms file is read from outside the repository and
never printed.

Usage:
  python experiments/anon_terms_check.py --ref msr2027-replication --terms ~/anon_terms.txt
"""
import argparse
import gzip
import io
import re
import subprocess
import sys
import tarfile
import zipfile
from collections import Counter, defaultdict

URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
GENERIC = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.)(?!pytest\.)[A-Za-z0-9-]+\.[A-Za-z]{2,}"),
    "home path": re.compile(r"/home/(?!runner\b|dev\b|user\b)[a-z][a-z0-9_-]*/"),
    "token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-(?:ant-)?[A-Za-z0-9_-]{20,})"),
}


def git(*args, binary=False):
    out = subprocess.run(["git", *args], capture_output=True, check=True).stdout
    return out if binary else out.decode()


def files(ref):
    for entry in git("ls-tree", "-r", "-z", ref, binary=True).split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            _, typ, sha = meta.split()
            if typ == b"blob":
                yield path.decode("utf-8", "replace"), sha.decode()


def mask(text, terms):
    rx = [re.compile(r"\b" + t + r"\b", re.I) for t in terms]   # terms used as regular expressions
    text = URL_RE.sub(lambda m: "XXXX" if any(r.search(m.group(0)) for r in rx) else m.group(0), text)
    for i, r in enumerate(rx, 1):
        text = r.sub(f"XXXX-{i}", text)
    return text


def archive_texts(name, data):
    try:
        if name.endswith((".tgz", ".tar.gz")):
            with tarfile.open(fileobj=io.BytesIO(data)) as tf:
                for m in tf.getmembers():
                    if m.isfile():
                        yield f"{name}:{m.name}", tf.extractfile(m).read()
        elif name.endswith(".gz"):
            yield name + ":gunzip", gzip.decompress(data)
        elif name.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for n in z.namelist():
                    yield f"{name}:{n}", z.read(n)
    except Exception as e:                          # unreadable archive: report, do not hide
        yield f"{name}:<unreadable {type(e).__name__}>", b""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--ref", required=True)
    ap.add_argument("--terms", required=True)
    args = ap.parse_args(argv)
    terms = [t.strip() for t in open(args.terms, encoding="utf-8") if t.strip()]
    raw = [re.compile(re.escape(t), re.I) for t in terms] + \
          [re.compile(re.escape(w), re.I) for t in terms for w in re.split(r"[\s.@]+", t)
           if len(w) >= 4 and w.isalpha()]                # words of multi-word terms (not numbers)
    residual, generic, binaries = defaultdict(Counter), defaultdict(Counter), []
    n_text = 0
    for path, sha in files(args.ref):
        data = git("cat-file", "-p", sha, binary=True)
        try:
            text = data.decode("utf-8")
            if "\0" in text:
                raise UnicodeDecodeError("utf-8", b"", 0, 1, "nul")
        except UnicodeDecodeError:
            hits = sum(len(r.findall(data.decode("latin-1"))) for r in raw[:len(terms)])
            inner = [(n, sum(len(r.findall(d.decode("latin-1"))) for r in raw[:len(terms)]))
                     for n, d in archive_texts(path, data)]
            binaries.append((path, len(data), hits, [x for x in inner if x[1]]))
            continue
        n_text += 1
        out = mask(text, terms)
        for r in raw:
            for m in r.findall(out):
                residual[path][m.lower()] += 1
        for label, r in GENERIC.items():
            for m in r.findall(out):
                generic[path][label] += 1
    print(f"ref {args.ref}: {n_text} text files checked, {len(binaries)} binary files, {len(terms)} terms")
    print(f"\nText files with residual terms after masking: {len(residual)}")
    for p, c in sorted(residual.items()):
        print(f"  {p}: {sum(c.values())} (term no. " +
              ", ".join(str(next((i for i, t in enumerate(terms, 1) if k in t.lower()), '?')) for k in c) + ")")
    print(f"\nText files with e-mail / home path / token after masking: {len(generic)}")
    for p, c in sorted(generic.items()):
        print(f"  {p}: {dict(c)}")
    print("\nBinary files (not rewritten by the service):")
    for p, size, hits, inner in binaries:
        flag = "TERMS FOUND" if hits or inner else "no term"
        print(f"  {p} ({size} bytes): {flag}" + (f", inside: {inner}" if inner else ""))
    return 1 if residual or any(h or i for _, _, h, i in binaries) else 0


if __name__ == "__main__":
    sys.exit(main())
