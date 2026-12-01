"""Deterministic tests for experiments/annotation_agreement.py (synthetic key, never the real one)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments import annotation_agreement as aa  # noqa: E402

MD = """# Seconda annotazione cieca
### M01 — dep_018 (dependency)
Giudizio: ☒ corretta  ☐ non corretta — nota: pin extra innocuo
### M02 — dep_020 (dependency)
Giudizio: ☐ corretta  [x] non corretta — nota:
### M03 — test_007 (test)
Giudizio: non corretta — nota: tolta l'altra opzione
### M04 — test_017 (test)
Giudizio: ☐ corretta  ☐ non corretta — nota:
### D01 — dep_001
Giudizio: x d'accordo  ☐ non d'accordo — nota:
### D02 — dep_002
Giudizio: ☐ d'accordo  ☒ non d'accordo — nota: troppo stretta
"""
KEY = {"items": {
    "M01": {"arm": "baseline", "model_id": "m", "case_id": "dep_018", "category": "dependency", "class": "E-extra",
            "correct": False, "reason": "r1"},
    "M02": {"arm": "baseline", "model_id": "m", "case_id": "dep_020", "category": "dependency", "class": "E-extra",
            "correct": False, "reason": "r2"},
    "M03": {"arm": "memory", "model_id": "m", "case_id": "test_007", "category": "test", "class": "valid",
            "correct": True, "reason": "r3"},
    "M04": {"arm": "memory", "model_id": "m", "case_id": "test_017", "category": "test", "class": "valid",
            "correct": True, "reason": "r4"},
    "D01": {"case_id": "dep_001", "dep_spec": {}}, "D02": {"case_id": "dep_002", "dep_spec": {}}}}


def test_parse_answers():
    items = aa.parse_md(MD)
    assert items["M01"]["answer"] is True and items["M01"]["note"] == "pin extra innocuo"
    assert items["M02"]["answer"] is False
    assert items["M03"]["answer"] is False            # the other option was deleted
    assert items["M04"]["answer"] is None             # nothing marked
    assert items["D01"]["answer"] is True and items["D02"]["answer"] is False


def test_kappa():
    assert aa.cohen_kappa([(True, True), (False, False)]) == (1.0, 1.0)
    po, k = aa.cohen_kappa([(True, True), (True, False), (False, False), (False, True)])
    assert po == 0.5 and k == 0.0


def test_report_hides_the_key(tmp_path, capsys):
    (tmp_path / "a.md").write_text(MD, encoding="utf-8")
    (tmp_path / "k.json").write_text(json.dumps(KEY), encoding="utf-8")
    aa.main(["--md", str(tmp_path / "a.md"), "--key", str(tmp_path / "k.json")])
    out = capsys.readouterr().out
    assert "M01 dep_018" in out and "M03 test_007" in out            # the two disagreements
    assert "E-extra" not in out and "valid" not in out and "r1" not in out
    assert "M04" in out.split("ambigua")[1]                          # unanswered item listed
    assert "D02 dep_002: non d'accordo; nota: troppo stretta" in out
    aa.main(["--md", str(tmp_path / "a.md"), "--key", str(tmp_path / "k.json"), "--show-key"])
    assert "E-extra" in capsys.readouterr().out
