"""Deterministic tests for experiments/ab_language_analysis.py (synthetic rows)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments import ab_language_analysis as al  # noqa: E402


def _rows(valid_by_case, variant):
    return [{"case_id": c, "variant": variant, "rep": i, "valid": int(i < k), "problems": ""}
            for c, k in valid_by_case.items() for i in range(5)]


def test_sign_test():
    assert al.sign_test(0, 0) == 1.0
    assert abs(al.sign_test(5, 0) - 0.0625) < 1e-12


def test_compare_counts_cases_not_repetitions():
    en = _rows({"a": 0, "b": 5, "c": 2}, "current")
    it = _rows({"a": 5, "b": 5, "c": 3}, "italian")
    r = al.compare(en, it, ["a", "b", "c"])
    assert (r["en"], r["it"], r["n"]) == (7, 13, 15)
    assert (r["it_better"], r["en_better"], r["ties"]) == (2, 0, 1)
    assert (r["maj_en"], r["maj_it"]) == (1, 3)
