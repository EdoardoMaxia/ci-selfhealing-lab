"""
Prompt-language A/B of the Dependency Agent (MSR 2027 revision, F7 §6): English (current) against
Italian prompts, per model, with case-level tests. Deterministic: reads the CSVs written by
experiments/ab_dependency_agent.py, no LLM, no network.

The 5 repetitions of a case at temperature 0 are almost deterministic, so the unit is the case:
  - sign test on the number of format-valid repetitions per case (Italian vs English);
  - "majority" = at least 3 of 5 repetitions format-valid, exact McNemar between the languages;
  - the same on the dependency cases of the main set (not in experiments/excluded_cases.json).

Usage:
  python experiments/ab_language_analysis.py \
      --dir experiments/results/ab_dependency --dir experiments/results/ab_dependency_f7
"""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = {"ollama_mistral7b": "Mistral 7B", "ollama_llama8b": "Llama 3.1 8B",
         "ollama_qwen3coder_30b": "Qwen3-Coder 30B"}
PROBLEMS = ("backtick", "dropped_base_lines", "bad_pin_kept", "invalid_line", "unchanged")


def sign_test(pos: int, neg: int) -> float:
    n = pos + neg
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(pos, neg) + 1)) / 2 ** n)


def load(directories):
    """{model_id: {variant: [rows]}} from ab_dependency__<model>__<variant>.csv."""
    out = defaultdict(dict)
    for d in directories:
        for p in sorted(Path(d).glob("ab_dependency__*__*.csv")):
            m = re.match(r"ab_dependency__(.+)__(current|italian)\.csv$", p.name)
            if m:
                out[m.group(1)][m.group(2)] = list(csv.DictReader(open(p, encoding="utf-8")))
    return out


def compare(rows_en, rows_it, cases):
    per = {}
    for v, rows in (("en", rows_en), ("it", rows_it)):
        c = defaultdict(int)
        for r in rows:
            c[r["case_id"]] += int(r["valid"])
        per[v] = c
    reps = Counter(r["case_id"] for r in rows_en)
    en = sum(per["en"][c] for c in cases)
    it = sum(per["it"][c] for c in cases)
    pos = sum(per["it"][c] > per["en"][c] for c in cases)
    neg = sum(per["it"][c] < per["en"][c] for c in cases)
    maj_en = {c for c in cases if per["en"][c] * 2 > reps[c]}
    maj_it = {c for c in cases if per["it"][c] * 2 > reps[c]}
    b, cc = len(maj_it - maj_en), len(maj_en - maj_it)
    return {"n_cases": len(cases), "n": sum(reps[c] for c in cases), "en": en, "it": it,
            "it_better": pos, "en_better": neg, "ties": len(cases) - pos - neg, "sign_p": sign_test(pos, neg),
            "maj_en": len(maj_en), "maj_it": len(maj_it), "maj_p": sign_test(b, cc),
            "per_case": {c: (per["en"][c], per["it"][c]) for c in cases}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--dir", action="append", default=None)
    ap.add_argument("--excluded", default=str(ROOT / "experiments" / "excluded_cases.json"))
    args = ap.parse_args(argv)
    dirs = args.dir or [ROOT / "experiments/results/ab_dependency", ROOT / "experiments/results/ab_dependency_f7"]
    excluded = {c["case_id"] for c in json.load(open(args.excluded, encoding="utf-8"))["cases"]}
    data = load(dirs)
    L = ["| Model | English | Italian | cases IT > EN / EN > IT / ties | sign test p | majority EN / IT (McNemar p) "
         "| main set: EN / IT (sign p) |", "|---|---|---|---|---|---|---|"]
    P = ["", "| Model | language | " + " | ".join(PROBLEMS) + " |", "|---|---|" + "---|" * len(PROBLEMS)]
    for m in [k for k in LABEL if k in data] + sorted(set(data) - set(LABEL)):
        v = data[m]
        if "current" not in v or "italian" not in v:
            continue
        cases = sorted({r["case_id"] for r in v["current"]})
        a = compare(v["current"], v["italian"], cases)
        mset = [c for c in cases if c not in excluded]
        b = compare(v["current"], v["italian"], mset)
        L.append(f"| {LABEL.get(m, m)} | {a['en']}/{a['n']} ({100 * a['en'] / a['n']:.1f}) | "
                 f"{a['it']}/{a['n']} ({100 * a['it'] / a['n']:.1f}) | {a['it_better']} / {a['en_better']} / {a['ties']} | "
                 f"{a['sign_p']:.3g} | {a['maj_en']} / {a['maj_it']} ({a['maj_p']:.3g}) | "
                 f"{b['en']}/{b['n']} / {b['it']}/{b['n']} ({b['sign_p']:.3g}) |")
        for lang, rows in (("English", v["current"]), ("Italian", v["italian"])):
            pc = Counter(p for r in rows for p in r["problems"].split("|") if p)
            P.append(f"| {LABEL.get(m, m)} | {lang} | " + " | ".join(str(pc[k]) for k in PROBLEMS) + " |")
    print("\n".join(L + P))


if __name__ == "__main__":
    main()
