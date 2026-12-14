"""Tests for examples/hooks/zugamind_context.py — the hook that reports what
ZugaMind found while you were away.

The formatter had no coverage at all until a wake session read its own
session-start block and found a blank line where a 900-second killed wake
child should have been. Both failure shapes below are verbatim from
zugamind/data/engine/journal.jsonl (2026-09-04 and 2026-09-03).
"""
from __future__ import annotations

import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent.parent.parent / "examples" / "hooks"
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

import zugamind_context  # noqa: E402


_TIMEOUT = {
    "kind": "harness_invocation", "ts": "2026-09-04T18:54:35.523016+00:00",
    "harness": "claude-code", "ok": False, "error": "timeout",
    "timeout_sec": 900, "killed_tree": True, "failure_reason": "resource: timeout",
    "stdout": "", "stderr": "",
}

_API_ERROR = {
    "kind": "harness_invocation", "ts": "2026-09-03T13:28:13.328437+00:00",
    "harness": "claude-code", "ok": False, "returncode": 1,
    "stdout": "API Error: 500 Internal server error. This is a server-side "
              "issue, usually temporary — try again in a moment.\n",
    "stderr": "",
}

_SUCCESS = {
    "kind": "harness_invocation", "ts": "2026-09-04T13:06:25.764145+00:00",
    "harness": "claude-code", "ok": True,
    "stdout": "Both artifacts are landed: the verdict entry and STATUS.md.\n",
}


def test_timeout_is_not_reported_as_an_empty_result():
    """A killed wake child produced no stdout. Reporting that as a bare
    'wake result:' reads as 'it ran and had nothing to say' — the opposite
    of what happened."""
    line = zugamind_context._format_findings([_TIMEOUT])
    assert "wake FAILED" in line
    assert "timed out" in line and "900s" in line
    assert "wake result" not in line
    assert not line.rstrip().endswith("wake result (claude-code):")


def test_api_error_stdout_is_not_presented_as_the_wakes_finding():
    """stdout on a failed invocation is the failure text, not a result.
    Labelling it 'wake result' makes an API outage look like a conclusion."""
    line = zugamind_context._format_findings([_API_ERROR])
    assert "wake FAILED" in line
    assert "wake result" not in line


def test_successful_wake_still_reports_its_stdout_unchanged():
    line = zugamind_context._format_findings([_SUCCESS])
    assert "wake result (claude-code):" in line
    assert "Both artifacts are landed" in line
    assert "FAILED" not in line


def test_alarm_formatting_is_untouched():
    line = zugamind_context._format_findings(
        [{"kind": "alarm", "ts": "2026-09-04T00:00:00+00:00", "detail": "disk low"}]
    )
    assert line == "- [2026-09-04T00:00:00+00:00] alarm: disk low"


# --- SessionStart: a 12-hour window, not a per-session cursor (2026-12-14) ---
# A new session never has a cursor, so session-start always showed the newest
# 3 findings in the whole journal under "since you last checked", re-showing
# day-old wakes to every new session. These pin the window behaviour.

import io
import json
from datetime import datetime, timedelta, timezone


def _journal(tmp_path, monkeypatch, ages_hours):
    """Write a journal with one alarm per age (hours before now), oldest first,
    plus noise kinds, and point the hook at it."""
    now = datetime.now(timezone.utc)
    lines = [json.dumps({"kind": "cycle", "ts": now.isoformat()})]
    for h in sorted(ages_hours, reverse=True):
        ts = (now - timedelta(hours=h)).isoformat()
        lines.append(json.dumps({"kind": "alarm", "ts": ts, "detail": f"age {h}h"}))
    lines.append(json.dumps({"kind": "alarm", "detail": "no ts at all"}))
    engine = tmp_path / "engine"
    engine.mkdir()
    journal = engine / "journal.jsonl"
    journal.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(zugamind_context, "_JOURNAL", journal)
    monkeypatch.setattr(zugamind_context, "_CURSOR_DIR", engine / "hook_cursors")
    return engine


def _run_session_start(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"session_id": "new-session"})))
    assert zugamind_context.main(["session-start"]) == 0
    out = capsys.readouterr().out
    return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else ""


def test_session_start_shows_only_the_last_12_hours(tmp_path, monkeypatch, capsys):
    _journal(tmp_path, monkeypatch, [1, 5, 30, 50])
    ctx = _run_session_start(monkeypatch, capsys)
    assert "age 1h" in ctx and "age 5h" in ctx
    assert "age 30h" not in ctx and "age 50h" not in ctx
    assert "no ts at all" not in ctx
    assert "in the last 12 hours" in ctx
    assert "since you last checked" not in ctx


def test_session_start_is_silent_when_nothing_is_recent(tmp_path, monkeypatch, capsys):
    _journal(tmp_path, monkeypatch, [20, 40])
    assert _run_session_start(monkeypatch, capsys) == ""


def test_session_start_writes_no_cursor(tmp_path, monkeypatch, capsys):
    engine = _journal(tmp_path, monkeypatch, [1])
    _run_session_start(monkeypatch, capsys)
    assert not (engine / "hook_cursors").exists() or not any((engine / "hook_cursors").iterdir())


def test_a_backlog_shows_the_newest_items_and_counts_the_rest(tmp_path, monkeypatch, capsys):
    _journal(tmp_path, monkeypatch, [1, 2, 3, 4, 5])
    ctx = _run_session_start(monkeypatch, capsys)
    assert "age 1h" in ctx and "age 3h" in ctx
    assert "age 5h" not in ctx
    assert "+2 older in the last 12 hours" in ctx
