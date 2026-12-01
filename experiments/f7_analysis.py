"""
F7 (MSR 2027 revision): do the main conclusions hold on the verified cases?
Deterministic: no LLM, no network, no git. Markdown on stdout.

  --section escalation  successes at attempt 1/2/3 (CI-passing and correct repair), cases sent to a human
                        below the confidence threshold, cases failed after three attempts, per model and arm,
                        on the main set (66), on the September run (150 = paper, 59 verified) and on the
                        78 F2 cases (sensitivity); split per category.
  --section models      model ranking (baseline), exact McNemar for adjacent pairs and Haiku vs Qwen3.8,
                        Router macro-F1.
  --section difficulty  SR per difficulty level (Easy / Medium / Hard).
  --section selfretrieval  upper-bound estimate of self-retrieval in the September memory arm.

Inputs as experiments/f6_analysis.py: --f2-dir, --a2-dir, --sept-dir; correct repair from
experiments/repair_classification.json (written by f6_analysis.py --classify).

Outcome of a case (one row of a run):
  T1/T2/T3   CI green on the fix commit of attempt 1/2/3 (fix_attempt; corrected rows: from the fix branch)
  human      escalated with no attempt: Router confidence < 0.5 or category "unknown" (agent/graph.py)
  failed     escalated after three attempts
  other      timeout / harness error
Old protocol (September): a success with a wrong Router category counts as a failure on the verified set
("misrouted"); on the 150 it counts as in the paper.
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments import f2_rerun_summary as f2s      # noqa: E402
from experiments import f6_analysis as f6            # noqa: E402
from experiments.dataset import DATASET              # noqa: E402

csv.field_size_limit(10 ** 9)
BY_ID = {e["id"]: e for e in DATASET}
MODELS = f2s.MODEL_ORDER
LABEL = f6.MODEL_LABEL
CATS = ("dependency", "config", "test")
LEVELS = ("easy", "medium", "hard")
ARMS = ("baseline", "memory")
ARM_LABEL = {"baseline": "senza memoria", "memory": "con memoria"}


def pct(k, n):
    return f"{100 * k / n:.1f}" if n else "—"


# ── outcomes ────────────────────────────────────────────────────────

def _attempt_from_correction(model, case, applied):
    for c in applied:
        if c["model_id"] == model and c["case_id"] == case:
            m = re.search(r"-t(\d)-", c.get("evidence", {}).get("fix_branch", ""))
            if m:
                return int(m.group(1))
    return None


def outcome(row, applied=(), verified=False):
    """T1/T2/T3, human, failed, other; 'misrouted' for an old-protocol success with a wrong Router category."""
    if f2s.is_success(row):
        if verified and row.get("router_category") != row["category"]:
            return "misrouted"
        t = row.get("fix_attempt") or _attempt_from_correction(row["model_id"], row["error_id"], applied)
        return f"T{int(float(t))}"
    status = str(row.get("final_status", ""))
    attempts = int(float(row.get("attempts_count") or 0))
    if status.startswith("escalated") and attempts == 0:
        return "human"
    if status.startswith("escalated"):
        return "failed"
    return "other"


def human_reason(row):
    try:
        conf = float(row.get("router_confidence") or 0)
    except ValueError:
        conf = 0.0
    return "confidenza < 0.5" if conf < 0.5 else f"categoria {row.get('router_category')}"


def load_classification():
    data = json.loads(f6.CLASSIFICATION_FILE.read_text(encoding="utf-8"))
    return {(e["arm"], e["model_id"], e["case_id"]): e for e in data["entries"]}


def corrected_runs(f2_dir, a2_dir):
    """{arm: {model: {case: row}}} on the 78 F2 cases (corrections applied), plus the applied corrections."""
    b = f2s.build(f2_dir, a2_dir, ROOT / "experiments" / "f2_corrections.json", cases=f2s.f2_cases())
    return b["merged"], b["applied"]


def sept_runs(sept_dir):
    return f6.load_plain_runs(sept_dir)


# ── escalation ──────────────────────────────────────────────────────

def escalation_counts(rows, cases, applied=(), verified=False, cls=None, arm=None, model=None):
    """Counter of outcomes on `cases` (valid rows only for protocol B), plus correct-repair T1/T2/T3."""
    c = Counter()
    for cid in cases:
        r = rows.get(cid)
        if r is None or ("valid_case" in r and r["valid_case"] != "" and not f2s.is_valid(r)):
            continue
        o = outcome(r, applied, verified)
        c["n"] += 1
        c[o] += 1
        if o == "human":
            c["human:" + human_reason(r)] += 1
        if cls is not None and o.startswith("T") and cls[(arm, model, cid)]["correct"]:
            c["ok" + o] += 1
    return c


def _row_cells(c, with_correct):
    ci = c["T1"] + c["T2"] + c["T3"]
    cells = [str(c["n"]), str(c["T1"]), str(c["T2"]), str(c["T3"]), f"{ci} ({pct(ci, c['n'])})", str(c["T2"] + c["T3"])]
    if with_correct:
        ok = c["okT1"] + c["okT2"] + c["okT3"]
        cells += [str(c["okT1"]), str(c["okT2"]), str(c["okT3"]), f"{ok} ({pct(ok, c['n'])})"]
    cells += [str(c["human"]), str(c["failed"]), str(c["other"])]
    return cells


def escalation_section(f2_dir, a2_dir, sept_dir):
    merged, applied = corrected_runs(f2_dir, a2_dir)
    cls = load_classification()
    S = f6.case_sets()
    MAIN, F2SET, VMAIN = sorted(S["main"]), sorted(S["f2"]), sorted(S["verified_main"])
    sept = sept_runs(sept_dir)
    L = ["## 1. Escalation: successi per tentativo", ""]

    hdr_c = ("| Braccio | Modello | n | T1 | T2 | T3 | CI verde | T2+T3 | T1 corr. | T2 corr. | T3 corr. | corrette | "
             "umano (sotto soglia) | falliti dopo 3 | timeout/errore |")
    L += [f"### 1.1 Set principale ({len(MAIN)} casi; senza memoria: dependency/config F2 e test A2; con memoria: F2)", "",
          hdr_c, "|---|---|" + "---|" * 13]
    totals = {}
    for arm in ARMS:
        for m in MODELS:
            c = escalation_counts(merged[arm].get(m, {}), MAIN, applied, cls=cls, arm=arm, model=m)
            totals[(arm, m)] = c
            L.append(f"| {ARM_LABEL[arm]} | {LABEL[m]} | " + " | ".join(_row_cells(c, True)) + " |")
    L += ["", "Casi mandati all'umano senza tentativi, per motivo: " + "; ".join(
        f"{LABEL[m]} {ARM_LABEL[arm]}: " + ", ".join(f"{k[6:]} {v}" for k, v in sorted(totals[(arm, m)].items())
                                                    if k.startswith("human:"))
        for arm in ARMS for m in MODELS if totals[(arm, m)]["human"]) + ".", ""]

    L += ["Successi al tentativo 2 o 3 sul set principale (caso, tentativo; * = riparazione non corretta):", ""]
    for arm in ARMS:
        for m in MODELS:
            rows = merged[arm].get(m, {})
            late = [(c, outcome(rows[c], applied)) for c in MAIN if c in rows and f2s.is_valid(rows[c])
                    and outcome(rows[c], applied) in ("T2", "T3")]
            if late:
                L.append(f"- {LABEL[m]} {ARM_LABEL[arm]}: " + ", ".join(
                    f"{c} {o}" + ("" if cls[(arm, m, c)]["correct"] else "*") for c, o in late))
    L.append("")

    hdr = "| Braccio | Modello | n | T1 | T2 | T3 | CI verde | T2+T3 | umano (sotto soglia) | falliti dopo 3 | timeout/errore |"
    L += ["### 1.2 Run di settembre, 150 casi (come nel paper)", "", hdr, "|---|---|" + "---|" * 9]
    for arm in ARMS:
        for m in MODELS:
            rows = sept[(arm, m)]
            c = escalation_counts(rows, sorted(rows))
            L.append(f"| {ARM_LABEL[arm]} | {LABEL[m]} | " + " | ".join(_row_cells(c, False)) + " |")
    L.append("")

    L += [f"### 1.3 Run di settembre, {len(VMAIN)} casi verificati (instradati male = fallimento)", "",
          hdr.replace("| timeout/errore |", "| timeout/errore | riusciti ma instradati male |"),
          "|---|---|" + "---|" * 10]
    for arm in ARMS:
        for m in MODELS:
            c = escalation_counts(sept[(arm, m)], VMAIN, verified=True)
            L.append(f"| {ARM_LABEL[arm]} | {LABEL[m]} | " + " | ".join(_row_cells(c, False)) + f" | {c['misrouted']} |")
    L.append("")

    L += [f"### 1.4 Sensibilità: i {len(F2SET)} casi di F2 (T1 / T2 / T3, CI verde; tra parentesi le corrette)", "",
          "| Modello | n | senza memoria T1 / T2 / T3 | con memoria T1 / T2 / T3 | umano (no-mem / mem) | falliti dopo 3 (no-mem / mem) |",
          "|---|---|---|---|---|---|"]
    for m in MODELS:
        cs = {arm: escalation_counts(merged[arm].get(m, {}), F2SET, applied, cls=cls, arm=arm, model=m) for arm in ARMS}
        tri = {arm: " / ".join(f"{cs[arm][t]} ({cs[arm]['ok' + t]})" for t in ("T1", "T2", "T3")) for arm in ARMS}
        L.append(f"| {LABEL[m]} | {cs['baseline']['n']} | {tri['baseline']} | {tri['memory']} | "
                 f"{cs['baseline']['human']} / {cs['memory']['human']} | {cs['baseline']['failed']} / {cs['memory']['failed']} |")
    L.append("")

    L += [f"### 1.5 Per categoria, set principale (T1 / T2 / T3 con CI verde, su n)", "",
          "| Braccio | Modello | " + " | ".join(f"{c} (n)" for c in CATS) + " |", "|---|---|---|---|---|"]
    for arm in ARMS:
        for m in MODELS:
            cells = []
            for cat in CATS:
                c = escalation_counts(merged[arm].get(m, {}), [x for x in MAIN if BY_ID[x]["category"] == cat], applied)
                cells.append(f"{c['T1']} / {c['T2']} / {c['T3']} ({c['n']})")
            L.append(f"| {ARM_LABEL[arm]} | {LABEL[m]} | " + " | ".join(cells) + " |")
    L.append("")
    L += [f"### 1.6 Per categoria, settembre 150 senza memoria (T1 / T2 / T3)", "",
          "| Modello | " + " | ".join(f"{c} (n)" for c in CATS) + " |", "|---|---|---|---|"]
    for m in MODELS:
        rows = sept[("baseline", m)]
        cells = []
        for cat in CATS:
            c = escalation_counts(rows, [x for x in rows if BY_ID[x]["category"] == cat])
            cells.append(f"{c['T1']} / {c['T2']} / {c['T3']} ({c['n']})")
        L.append(f"| {LABEL[m]} | " + " | ".join(cells) + " |")
    L.append("")
    return "\n".join(L)


# ── models ──────────────────────────────────────────────────────────

def macro_f1(rows, cases):
    """Router macro-F1 over the three categories; any other prediction (unknown, malformed) is a miss."""
    tp, fp, fn = Counter(), Counter(), Counter()
    per = {}
    for cid in cases:
        r = rows.get(cid)
        if r is None:
            continue
        true, pred = r["category"], r.get("router_category", "")
        if pred == true:
            tp[true] += 1
        else:
            fn[true] += 1
            if pred in CATS:
                fp[pred] += 1
    for c in CATS:
        p = tp[c] / (tp[c] + fp[c]) if tp[c] + fp[c] else 0.0
        rcl = tp[c] / (tp[c] + fn[c]) if tp[c] + fn[c] else 0.0
        per[c] = 2 * p * rcl / (p + rcl) if p + rcl else 0.0
    return 100 * sum(per.values()) / 3, {c: 100 * v for c, v in per.items()}


def models_section(f2_dir, a2_dir, sept_dir):
    merged, applied = corrected_runs(f2_dir, a2_dir)
    cls = load_classification()
    S = f6.case_sets()
    MAIN, VMAIN = sorted(S["main"]), sorted(S["verified_main"])
    sept = sept_runs(sept_dir)
    L = ["## 2. Confronto fra modelli (senza memoria)", ""]

    def good(model, metric, which="main"):
        if which == "main":
            rows = merged["baseline"][model]
            ok = {c for c in MAIN if f2s.is_valid(rows[c]) and f2s.is_success(rows[c])}
            if metric == "correct":
                ok = {c for c in ok if cls[("baseline", model, c)]["correct"]}
            return ok, set(MAIN)
        rows = sept[("baseline", model)]
        if which == "sept150":
            return {c for c, r in rows.items() if f2s.is_success(r)}, set(rows)
        return {c for c in VMAIN if f6.ok_routed(rows[c])}, set(VMAIN)

    def ranking(metric, which):
        vals = []
        for m in MODELS:
            g, n = good(m, metric, which)
            vals.append((len(g), m, len(n)))
        vals.sort(key=lambda x: (-x[0], MODELS.index(x[1])))
        return vals

    def rank_str(vals):
        out, prev, pos = [], None, 0
        for i, (k, m, n) in enumerate(vals):
            if k != prev:
                pos = i + 1
            prev = k
            out.append(f"{pos}. {LABEL[m]} {pct(k, n)} ({k}/{n})")
        return out

    rankings = {("correct", "main"): ranking("correct", "main"), ("ci", "main"): ranking("ci", "main"),
                ("ci", "sept150"): ranking("ci", "sept150"), ("ci", "v59"): ranking("ci", "v59")}
    cols = [("Corretta, set principale", ("correct", "main")), ("CI verde, set principale", ("ci", "main")),
            ("Paper (150, settembre)", ("ci", "sept150")), (f"Verificati {len(VMAIN)} (settembre)", ("ci", "v59"))]
    L += ["### 2.1 Classifiche", "", "| Posizione | " + " | ".join(c for c, _ in cols) + " |",
          "|---|" + "---|" * len(cols)]
    strs = [rank_str(rankings[k]) for _, k in cols]
    for i in range(len(MODELS)):
        L.append(f"| {i + 1} | " + " | ".join(s[i].split('. ', 1)[1] + (" (pari)" if s[i].split('.')[0] != str(i + 1) else "")
                                              for s in strs) + " |")
    L += ["", "\"(pari)\": stesso numero di successi del modello sopra.", ""]

    L += ["### 2.2 McNemar esatto, coppie adiacenti e Haiku vs Qwen3.8 (stessi casi, senza memoria)", "",
          "| Insieme | Metrica | Coppia (A vs B) | A | B | solo A | solo B | p |", "|---|---|---|---|---|---|---|---|"]
    for (metric, which), label in ((("correct", "main"), f"principale ({len(MAIN)})"), (("ci", "main"), f"principale ({len(MAIN)})"),
                                   (("ci", "sept150"), "paper (150)"), (("ci", "v59"), f"verificati ({len(VMAIN)})")):
        order = [m for _, m, _ in rankings[(metric, which)]]
        pairs = list(zip(order, order[1:]))
        if ("anthropic_haiku", "ollama_qwen38_27b") not in pairs and ("ollama_qwen38_27b", "anthropic_haiku") not in pairs:
            pairs.append(("anthropic_haiku", "ollama_qwen38_27b"))
        for a, bm in pairs:
            ga, na = good(a, metric, which)
            gb, nb = good(bm, metric, which)
            common = na & nb
            onlya = len((ga - gb) & common)
            onlyb = len((gb - ga) & common)
            L.append(f"| {label} | {'corretta' if metric == 'correct' else 'CI verde'} | {LABEL[a]} vs {LABEL[bm]} | "
                     f"{len(ga & common)}/{len(common)} | {len(gb & common)}/{len(common)} | {onlya} | {onlyb} | "
                     f"{f2s.mcnemar_p(onlya, onlyb):.3f} |")
    L.append("")

    sup = Counter(BY_ID[c]["category"] for c in MAIN)
    L += ["### 2.3 Router: macro-F1 (dependency, test, config; \"unknown\" o altre etichette = errore)", "",
          f"Supporto sul set principale: dependency {sup['dependency']}, test {sup['test']}, config {sup['config']}.", "",
          f"| Modello | principale {len(MAIN)}: macro-F1 senza / con memoria | F1 dep / test / config (senza memoria) | "
          f"accuratezza (senza memoria) | errori per categoria vera → predetta | settembre 150: macro-F1 (paper) | "
          f"settembre {len(VMAIN)}: macro-F1 / accuratezza |", "|---|---|---|---|---|---|---|"]
    for m in MODELS:
        rows0 = merged["baseline"][m]
        f_main0, per0 = macro_f1(rows0, MAIN)
        f_main1, _ = macro_f1(merged["memory"][m], MAIN)
        f150, _ = macro_f1(sept[("baseline", m)], sorted(sept[("baseline", m)]))
        f59, _ = macro_f1(sept[("baseline", m)], VMAIN)
        acc = sum(rows0[c]["router_category"] == rows0[c]["category"] for c in MAIN)
        acc59 = sum(sept[("baseline", m)][c]["router_category"] == BY_ID[c]["category"] for c in VMAIN)
        ab = lambda x: {"dependency": "dep", "config": "conf"}.get(x, x) or "(vuoto)"
        err = Counter(f"{ab(rows0[c]['category'])}→{ab(rows0[c]['router_category'])}" for c in MAIN
                      if rows0[c]["router_category"] != rows0[c]["category"])
        L.append(f"| {LABEL[m]} | {f_main0:.2f} / {f_main1:.2f} | " + " / ".join(f"{per0[c]:.1f}" for c in ("dependency", "test", "config"))
                 + f" | {acc}/{len(MAIN)} ({pct(acc, len(MAIN))}) | " + ", ".join(f"{k} ×{v}" for k, v in sorted(err.items()))
                 + f" | {f150:.2f} | {f59:.2f} / {pct(acc59, len(VMAIN))} |")
    L.append("")
    return "\n".join(L)


# ── difficulty ──────────────────────────────────────────────────────

def fisher_exact(a, b, c, d):
    """Two-sided Fisher exact test for the 2x2 table [[a, b], [c, d]]."""
    from math import comb
    n, r1, c1 = a + b + c + d, a + b, a + c
    if n == 0:
        return 1.0
    prob = lambda x: comb(r1, x) * comb(n - r1, c1 - x) / comb(n, c1)
    p0 = prob(a)
    return min(1.0, sum(prob(x) for x in range(max(0, c1 - (n - r1)), min(r1, c1) + 1) if prob(x) <= p0 * (1 + 1e-9)))


def difficulty_section(f2_dir, a2_dir, sept_dir):
    merged, applied = corrected_runs(f2_dir, a2_dir)
    cls = load_classification()
    S = f6.case_sets()
    MAIN, VMAIN = sorted(S["main"]), sorted(S["verified_main"])
    sept = sept_runs(sept_dir)
    lv = lambda cases: {l: [c for c in cases if BY_ID[c]["difficulty"] == l] for l in LEVELS}
    L = ["## 3. Difficoltà", ""]

    def table(title, cases, getter):
        by = lv(cases)
        out = [title, "", "| Modello | " + " | ".join(f"{l.capitalize()} (n={len(by[l])})" for l in LEVELS)
               + " | Hard − Medium (pp) | Fisher esatto Hard vs Medium (p) |", "|---|---|---|---|---|---|"]
        for m in MODELS:
            vals = []
            for l in LEVELS:
                k = sum(getter(m, c) for c in by[l])
                vals.append((k, len(by[l])))
            d = 100 * vals[2][0] / vals[2][1] - 100 * vals[1][0] / vals[1][1] if vals[1][1] and vals[2][1] else float("nan")
            (km, nm), (kh, nh) = vals[1], vals[2]
            out.append(f"| {LABEL[m]} | " + " | ".join(f"{pct(k, n)} ({k}/{n})" for k, n in vals)
                       + f" | {d:+.1f} | {fisher_exact(kh, nh - kh, km, nm - km):.3f} |")
        return out + [""]

    def by_category(title, cases, getter):
        out = [title, "", "| Modello | " + " | ".join(f"{cat} E / M / H" for cat in CATS) + " |", "|---|---|---|---|"]
        for m in MODELS:
            cells = []
            for cat in CATS:
                parts = []
                for l in LEVELS:
                    cs = [c for c in cases if BY_ID[c]["category"] == cat and BY_ID[c]["difficulty"] == l]
                    parts.append(f"{sum(getter(m, c) for c in cs)}/{len(cs)}" if cs else "—")
                cells.append(" / ".join(parts))
            out.append(f"| {LABEL[m]} | " + " | ".join(cells) + " |")
        return out + [""]

    main_ci = lambda m, c: f2s.is_success(merged["baseline"][m][c]) and f2s.is_valid(merged["baseline"][m][c])
    main_ok = lambda m, c: main_ci(m, c) and cls[("baseline", m, c)]["correct"]
    L += table(f"### 3.1 Set principale ({len(MAIN)}), senza memoria, CI verde", MAIN, main_ci)
    L += table(f"### 3.2 Set principale ({len(MAIN)}), senza memoria, riparazione corretta", MAIN, main_ok)
    L += table("### 3.3 Settembre, 150 casi, senza memoria (come nel paper)", sorted(BY_ID),
               lambda m, c: f2s.is_success(sept[("baseline", m)][c]))
    L += table(f"### 3.4 Settembre, {len(VMAIN)} verificati, senza memoria (instradati male = fallimento)", VMAIN,
               lambda m, c: f6.ok_routed(sept[("baseline", m)][c]))
    L += by_category(f"### 3.5 Set principale ({len(MAIN)}), senza memoria, CI verde per categoria e livello", MAIN, main_ci)
    L += by_category("### 3.6 Settembre, 150 casi, senza memoria, per categoria e livello", sorted(BY_ID),
                     lambda m, c: f2s.is_success(sept[("baseline", m)][c]))
    comp = {cat: Counter(BY_ID[c]["difficulty"] for c in MAIN if BY_ID[c]["category"] == cat) for cat in CATS}
    L += ["Composizione del set principale per livello: " +
          "; ".join(f"{cat} " + ", ".join(f"{l} {comp[cat][l]}" for l in LEVELS) for cat in CATS) + ".", ""]
    return "\n".join(L)


# ── self-retrieval in the September memory arm (estimate) ───────────

# Retrieval at attempt 3 in the evaluated code (68a3924 + 41254b7): top-3 episodes with outcome "success"
# and error_category == the category the specialist passes; no case_id filter. The Dependency Agent passes
# "dependency", the Config Agent "config" and the Test Agent "config" too (bug fixed in 54d8b41).
# An episode's error_category is the Router category of the run that saved it.
SEPT_QUERY = {"dependency": "dependency", "test": "config", "config": "config"}


def selfretrieval_section(f2_dir, a2_dir, sept_dir, store_run=("memory", "anthropic_haiku")):
    sept = sept_runs(sept_dir)
    store = sept[store_run]
    succ_cat = Counter(r["router_category"] for r in store.values() if f2s.is_success(r))
    L = ["## 4. Self-retrieval nel braccio con memoria di settembre (stima, limite superiore)", "",
         f"Store ricostruito dalla run Haiku con memoria del paper: {len(store)} casi, "
         f"{sum(f2s.is_success(r) for r in store.values())} episodi `success` (per categoria del Router di Haiku: "
         + ", ".join(f"{k or '(vuoto)'} {v}" for k, v in sorted(succ_cat.items())) + "), "
         f"{sum(not f2s.is_success(r) for r in store.values())} non riusciti (non recuperabili: il filtro vuole `success`).", "",
         "| Modello | casi con episodi recuperati al T3 | di cui con l'episodio Haiku dello stesso caso recuperabile "
         "(dep / test / config) | riusciti fra questi | guadagnati rispetto al no-mem fra questi | Δ netto del paper (b − c) | "
         "Δ netto senza quei guadagni | guadagni del braccio con memoria al T1 / T2 / T3 |",
         "|---|---|---|---|---|---|---|---|"]
    for m in MODELS[1:]:
        mem, base = sept[("memory", m)], sept[("baseline", m)]
        t3 = [c for c, r in mem.items() if str(r.get("memory_hits")) == "1"]
        selfr = [c for c in t3 if f2s.is_success(store[c])
                 and store[c]["router_category"] == SEPT_QUERY.get(mem[c]["router_category"], "?")]
        succ = [c for c in selfr if f2s.is_success(mem[c])]
        gained = [c for c in mem if f2s.is_success(mem[c]) and not f2s.is_success(base[c])]
        lost = [c for c in mem if not f2s.is_success(mem[c]) and f2s.is_success(base[c])]
        gself = [c for c in succ if c in gained]
        by = Counter(BY_ID[c]["category"] for c in selfr)
        att = Counter(outcome(mem[c]) for c in gained)
        L.append(f"| {LABEL[m]} | {len(t3)} | {len(selfr)} ({by['dependency']} / {by['test']} / {by['config']}) | "
                 f"{len(succ)} | {len(gself)}" + (f" ({', '.join(gself)})" if gself else "") +
                 f" | {len(gained) - len(lost):+d} ({len(gained)} − {len(lost)}) | {len(gained) - len(gself) - len(lost):+d} | "
                 f"{att['T1']} / {att['T2']} / {att['T3']} |")
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--f2-dir", type=Path, default=ROOT / "experiments" / "results" / "f2_rerun")
    ap.add_argument("--a2-dir", type=Path, default=ROOT / "experiments" / "results" / "a2_test_rerun")
    ap.add_argument("--sept-dir", type=Path, default=ROOT / "experiments" / "results" / "sept_paper")
    ap.add_argument("--section", nargs="+", default=["escalation", "models", "difficulty", "selfretrieval"],
                    choices=["escalation", "models", "difficulty", "selfretrieval"])
    args = ap.parse_args()
    fn = {"escalation": escalation_section, "models": models_section, "difficulty": difficulty_section,
          "selfretrieval": selfretrieval_section}
    print("\n".join(fn[s](args.f2_dir, args.a2_dir, args.sept_dir) for s in args.section))


if __name__ == "__main__":
    main()
