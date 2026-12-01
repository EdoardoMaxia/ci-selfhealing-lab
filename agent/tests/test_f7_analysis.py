"""Deterministic tests for experiments/f7_analysis.py (outcome classes, Router macro-F1)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments import f7_analysis as f7  # noqa: E402


def row(**kw):
    base = {"model_id": "m", "error_id": "dep_001", "category": "dependency", "router_category": "dependency",
            "router_confidence": "0.9", "success": "0", "final_status": "escalated", "attempts_count": "3", "fix_attempt": ""}
    base.update(kw)
    return base


def test_outcome_classes():
    assert f7.outcome(row(success="1", final_status="fixed", attempts_count="2", fix_attempt="2")) == "T2"
    assert f7.outcome(row()) == "failed"
    assert f7.outcome(row(attempts_count="0", router_confidence="0.3")) == "human"
    assert f7.human_reason(row(attempts_count="0", router_confidence="0.3")) == "confidenza < 0.5"
    assert f7.outcome(row(final_status="timeout", attempts_count="0")) == "other"
    # old protocol: a success with the wrong Router category is a failure on the verified set
    r = row(success="1", final_status="fixed", attempts_count="1", fix_attempt="1", router_category="test")
    assert f7.outcome(r) == "T1" and f7.outcome(r, verified=True) == "misrouted"
    # corrected row without fix_attempt: attempt from the fix branch of the correction
    r = row(success="1", final_status="fixed (corrected)", fix_attempt="", error_id="dep_002")
    applied = [{"model_id": "m", "case_id": "dep_002", "evidence": {"fix_branch": "fix/ai-dependency-438ad80-t1-164240"}}]
    assert f7.outcome(r, applied) == "T1"


def test_macro_f1():
    rows = {"a": {"category": "dependency", "router_category": "dependency"},
            "b": {"category": "test", "router_category": "test"},
            "c": {"category": "config", "router_category": "dependency"},
            "d": {"category": "config", "router_category": "config"}}
    macro, per = f7.macro_f1(rows, list(rows))
    assert round(per["dependency"], 2) == 66.67 and per["test"] == 100.0 and round(per["config"], 2) == 66.67
    assert round(macro, 2) == 77.78
    # an unknown prediction is a miss for its true class, not a false positive for any class
    rows["e"] = {"category": "test", "router_category": "unknown"}
    _, per = f7.macro_f1(rows, list(rows))
    assert round(per["test"], 2) == 66.67 and round(per["dependency"], 2) == 66.67


def test_fisher_exact():
    assert abs(f7.fisher_exact(3, 0, 0, 3) - 0.1) < 1e-12
    assert abs(f7.fisher_exact(1, 1, 1, 1) - 1.0) < 1e-12
