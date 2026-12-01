"""
Agreement between the first annotator (key) and the blind second annotation (F6 step 4, F7.7).

Reads experiments/annotation/blind_second_annotation.md after the second annotator has marked, for every
item, one of the two boxes on its "Giudizio:" line (replace the box with x, X, ☒, ☑ or ✓, or delete the
other option), and compares it with blind_second_annotation_key.json.

  M items (repairs):  correct / not correct  -> Cohen's kappa, observed agreement, 2x2 table
  D items (DEP_SPEC): agree / disagree with the rule -> share of rules the second annotator accepts

By default the output never shows the key: per disagreement it prints the item id, the case and the
second annotator's answer and note. --show-key adds the first annotator's class and reason.

Usage:
  python experiments/annotation_agreement.py [--md FILE] [--key FILE] [--show-key]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MD = ROOT / "experiments" / "annotation" / "blind_second_annotation.md"
DEFAULT_KEY = ROOT / "experiments" / "annotation" / "blind_second_annotation_key.json"
HEAD_RE = re.compile(r"^### ([MD]\d{2}) — (\S+)")
MARK = r"(?:\[[xX]\]|[xX☒☑✓✔■])"
EMPTY = r"(?:☐|\[ \])"
OPTIONS = {"M": ("corretta", "non corretta"), "D": ("d'accordo", "non d'accordo")}


def parse_answer(kind, line):
    """True (first option), False (second), None (unmarked or ambiguous); plus the note."""
    pos, neg = OPTIONS[kind]
    body, _, note = line.partition("nota:")
    marked_neg = re.search(MARK + r"\s*" + re.escape(neg), body) is not None
    # the positive option is a prefix of the negative one ("corretta" / "non corretta"): look for it alone
    marked_pos = re.search(MARK + r"\s*" + re.escape(pos) + r"(?!\w)", body) is not None and \
        re.search(MARK + r"\s*" + re.escape(pos), body.replace(neg, "")) is not None
    has_pos = re.search(r"(?<!non )" + re.escape(pos), body) is not None
    has_neg = neg in body
    if marked_pos != marked_neg:
        return marked_pos, note.strip()
    if not marked_pos and not marked_neg and has_pos != has_neg:      # the other option was deleted
        return has_pos and not has_neg, note.strip()
    return None, note.strip()


def parse_md(text):
    items, cur = {}, None
    for line in text.splitlines():
        m = HEAD_RE.match(line)
        if m:
            cur = (m.group(1), m.group(2))
            continue
        if cur and line.startswith("Giudizio:"):
            ans, note = parse_answer(cur[0][0], line[len("Giudizio:"):])
            items[cur[0]] = {"case_id": cur[1], "answer": ans, "note": note}
            cur = None
    return items


def cohen_kappa(pairs):
    n = len(pairs)
    if not n:
        return float("nan"), float("nan")
    po = sum(a == b for a, b in pairs) / n
    p1 = sum(a for a, _ in pairs) / n
    p2 = sum(b for _, b in pairs) / n
    pe = p1 * p2 + (1 - p1) * (1 - p2)
    return po, (po - pe) / (1 - pe) if pe < 1 else float("nan")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--md", type=Path, default=DEFAULT_MD)
    ap.add_argument("--key", type=Path, default=DEFAULT_KEY)
    ap.add_argument("--show-key", action="store_true", help="also print the first annotator's label for disagreements")
    args = ap.parse_args(argv)
    ann = parse_md(args.md.read_text(encoding="utf-8"))
    key = json.loads(args.key.read_text(encoding="utf-8"))["items"]
    out = []
    missing = sorted(i for i in key if ann.get(i, {}).get("answer") is None)
    m_ids = sorted(i for i in key if i.startswith("M") and i not in missing)
    d_ids = sorted(i for i in key if i.startswith("D") and i not in missing)

    pairs = [(bool(key[i]["correct"]), ann[i]["answer"]) for i in m_ids]
    po, kappa = cohen_kappa(pairs)
    tab = {(a, b): sum(1 for p in pairs if p == (a, b)) for a in (True, False) for b in (True, False)}
    out += [f"## Riparazioni (M): {len(m_ids)} annotate su {sum(1 for i in key if i.startswith('M'))}", "",
            f"- accordo osservato: {po:.3f}" if pairs else "- accordo osservato: —",
            f"- kappa di Cohen: {kappa:.3f}" if pairs else "- kappa di Cohen: —",
            f"- tabella (prima annotazione × seconda): corretta×corretta {tab[(True, True)]}, "
            f"corretta×non corretta {tab[(True, False)]}, non corretta×corretta {tab[(False, True)]}, "
            f"non corretta×non corretta {tab[(False, False)]}", ""]
    dis = [i for i in m_ids if bool(key[i]["correct"]) != ann[i]["answer"]]
    out += [f"Disaccordi ({len(dis)}):", ""]
    for i in dis:
        a = ann[i]
        line = f"- {i} {a['case_id']}: seconda annotazione = {'corretta' if a['answer'] else 'non corretta'}"
        line += f"; nota: {a['note']}" if a["note"] else ""
        if args.show_key:
            line += f" | prima annotazione: {key[i]['class']} ({key[i]['arm']}, {key[i]['model_id']}): {key[i]['reason']}"
        out.append(line)
    agree = [i for i in d_ids if ann[i]["answer"]]
    out += ["", f"## Regole DEP_SPEC (D): {len(d_ids)} annotate, d'accordo {len(agree)}"
            + (f" ({100 * len(agree) / len(d_ids):.1f}%)" if d_ids else ""), ""]
    for i in d_ids:
        if not ann[i]["answer"]:
            out.append(f"- {i} {ann[i]['case_id']}: non d'accordo; nota: {ann[i]['note'] or '—'}")
    if missing:
        out += ["", f"Voci senza risposta o con risposta ambigua ({len(missing)}): {', '.join(missing)}"]
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
