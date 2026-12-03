"""Deterministic tests for experiments/fetch_actions_logs.py (no network)."""
import io
import json
import sys
import zipfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments import fetch_actions_logs as fa  # noqa: E402


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


def test_split_window_covers_without_overlap():
    a, b = fa.parse_window("2026-09-07T22:00:00Z..2026-09-10T21:59:59Z")
    (s1, e1), (s2, e2) = fa.split_window(a, b)
    assert s1 == a and e2 == b
    assert s2 - e1 == timedelta(seconds=1)
    assert e1 < s2 <= e2


def test_job_logs_prefers_top_level_files():
    data = _zip({"0_test.txt": "﻿full log\n", "test/1_Set up job.txt": "step 1\n",
                 "test/2_Run tests.txt": "step 2\n"})
    assert fa.job_logs_from_zip(data) == {"test": "full log\n"}


def test_job_logs_joins_steps_in_order_when_no_top_level_file():
    data = _zip({"build/10_Post.txt": "ten", "build/2_Run.txt": "two\n", "build/1_Set up.txt": "one\n"})
    assert fa.job_logs_from_zip(data) == {"build": "one\ntwo\nten\n"}


def test_safe_name():
    assert fa.safe_name("test (3.11) / unit") == "test_3.11_unit"
    assert fa.safe_name("///") == "job"


def test_load_index_keeps_last_entry(tmp_path):
    p = tmp_path / "index.jsonl"
    p.write_text(json.dumps({"run_id": 1, "status": "error"}) + "\n"
                 + json.dumps({"run_id": 1, "status": "ok"}) + "\n", encoding="utf-8")
    assert fa.load_index(p)["1"]["status"] == "ok"


class _Resp:
    def __init__(self, payload):
        self.payload, self.status_code, self.headers, self.text = payload, 200, {}, ""

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


class _Session:
    """Fake API: 2500 runs spread over the window, capped at 1000 per query like GitHub."""

    def __init__(self, start, end, n=2500):
        step = (end - start) / n
        self.runs = [{"id": i, "created_at": fa.fmt_ts(start + step * i)} for i in range(n)]

    def get(self, url, params=None, timeout=None):
        a, b = fa.parse_window(params["created"])
        hits = [r for r in self.runs if a <= fa.parse_ts(r["created_at"]) <= b]
        page = hits[: fa.MAX_PER_QUERY][(params["page"] - 1) * 100: params["page"] * 100]
        return _Resp({"total_count": len(hits), "workflow_runs": page})


def test_list_runs_splits_until_complete():
    a, b = fa.parse_window("2026-09-07T22:00:00Z..2026-09-10T21:59:59Z")
    gh = fa.Client(_Session(a, b), "owner/repo")
    runs = gh.list_runs(a, b)
    assert sorted(r["id"] for r in runs) == list(range(2500))


class _Flaky:
    """Fails with a network error twice, then answers."""

    def __init__(self):
        self.calls = 0

    def get(self, url, params=None, timeout=None):
        import requests
        self.calls += 1
        if self.calls <= 2:
            raise requests.exceptions.ChunkedEncodingError("Response ended prematurely")
        return _Resp({"ok": True})


def test_get_retries_network_errors(monkeypatch):
    monkeypatch.setattr(fa.time, "sleep", lambda s: None)
    s = _Flaky()
    r = fa.Client(s, "owner/repo").get("https://api.github.com/x")
    assert r.json() == {"ok": True} and s.calls == 3
