"""Deterministic tests for experiments/fetch_precheck_logs.py (no network)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments import fetch_precheck_logs as fp  # noqa: E402

LOG = """﻿2026-11-26T00:48:27.1000000Z Current runner version: '2.330.0'
2026-11-26T00:48:28.1000000Z ##[group]Run actions/checkout@v4
2026-11-26T00:48:28.2000000Z with:
2026-11-26T00:48:28.3000000Z ##[endgroup]
2026-11-26T00:48:30.1000000Z ##[group]Run python -m pip install --upgrade pip
2026-11-26T00:48:30.2000000Z \x1b[36;1mpip install -r requirements.txt\x1b[0m
2026-11-26T00:48:30.3000000Z ##[endgroup]
2026-11-26T00:48:35.1000000Z ERROR: Could not find a version that satisfies the requirement numpy==99.0.0
2026-11-26T00:48:35.2000000Z ERROR: No matching distribution found for numpy==99.0.0
2026-11-26T00:48:35.3000000Z ##[error]Process completed with exit code 1.
2026-11-26T00:48:36.1000000Z Post job cleanup.
2026-11-26T00:48:36.2000000Z [command]/usr/bin/git version
"""


def test_failed_step_section_keeps_only_failed_step():
    section = fp.failed_step_section(fp.clean_lines(LOG))
    assert section[0] == "##[group]Run python -m pip install --upgrade pip"
    assert section[1] == "pip install -r requirements.txt"
    assert section[-1] == "##[error]Process completed with exit code 1."
    assert not any("checkout" in l or "Post job" in l for l in section)


def test_error_lines():
    lines = fp.error_lines(fp.failed_step_section(fp.clean_lines(LOG)))
    assert lines == ["ERROR: Could not find a version that satisfies the requirement numpy==99.0.0",
                     "ERROR: No matching distribution found for numpy==99.0.0",
                     "##[error]Process completed with exit code 1."]


def test_no_error_returns_all():
    lines = ["a", "b"]
    assert fp.failed_step_section(lines) == lines
