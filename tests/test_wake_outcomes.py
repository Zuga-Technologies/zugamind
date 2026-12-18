"""wake_outcomes.py: grading what each wake led to (0.9.0)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import wake_outcomes as wo
import wake_receipts as wr

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _iso(t):
    return t.isoformat().replace("+00:00", "Z")


def _git(repo, *args, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
    if when is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when.isoformat()
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env=env).stdout


def _commit(repo, path, subject, when):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(subject, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "-q", "-m", subject, when=when)
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _commit(r, "README", "init", T0 - timedelta(days=2))
    return r


def _session(folder, name, start, end, calls, briefing="zugamind_briefing_abc.md"):
    """Write a Claude Code style session log; calls = [(name, input, is_error, output)]."""
    lines = [{"type": "user", "timestamp": _iso(start),
              "message": {"content": f"Read the briefing at /tmp/{briefing} and act on it"}}]
    t = start
    for i, (tool, inp, err, out) in enumerate(calls):
        t = t + timedelta(seconds=10)
        lines.append({"type": "assistant", "timestamp": _iso(t), "message": {"content": [
            {"type": "tool_use", "id": f"tu{i}", "name": tool, "input": inp}]}})
        lines.append({"type": "user", "timestamp": _iso(t), "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"tu{i}", "is_error": err, "content": out}]}})
    lines.append({"type": "assistant", "timestamp": _iso(end), "message": {"content": "done"}})
    (folder / f"{name}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n",
                                          encoding="utf-8")


def _journal(path, wakes):
    """wakes = [(end_time, source)]; each gets a winning cycle just before it."""
    ev = []
    for end, src in wakes:
        ev.append({"ts": _iso(end - timedelta(minutes=10)), "kind": "cycle",
                   "winner": {"source_module": src, "salience": 0.8}})
        ev.append({"ts": _iso(end + timedelta(seconds=5)), "kind": "harness_invocation",
                   "ok": True, "harness": "claude-code"})
    ev.append({"ts": _iso(T0 - timedelta(hours=1)), "kind": "harness_invocation", "ok": False})
    ev.append({"ts": _iso(T0 - timedelta(hours=2)), "kind": "harness_invocation", "ok": True,
               "dry_run": True})
    path.write_text("\n".join(json.dumps(x) for x in ev) + "\n", encoding="utf-8")
    return wr.read_events([path])


# --- commit subject extraction ---------------------------------------------------------

@pytest.mark.parametrize("cmd,want", [
    ('git commit -q -m "fix: a thing"', "fix: a thing"),
    ("git -C /r commit -m 'fix: single quoted'", "fix: single quoted"),
    ('git commit -m "price at \\$8, not \\$10"', "price at $8, not $10"),
    ("git commit -m \"$(cat <<'EOF'\nfeat: heredoc subject\n\nbody line\nEOF\n)\"", "feat: heredoc subject"),
    ("git commit -q -F - <<'EOF'\nfix(x): stdin heredoc\n\nbody\nEOF\ngit log -1", "fix(x): stdin heredoc"),
    ("git commit -q -m @'\nps: here-string subject\n\nbody\n'@; git push", "ps: here-string subject"),
])
def test_commit_subject_forms(cmd, want):
    assert wo._commit_subjects(cmd) == [want]


# --- classification -----------------------------------------------------------------

def test_refused_calls_do_not_count_and_reads_are_not_writes():
    k = wo.classify_calls([
        {"name": "Bash", "input": {"command": "git commit -m 'blocked'"}, "error": True, "output": ""},
        {"name": "Read", "input": {"file_path": "/x"}, "error": False, "output": ""},
        {"name": "mcp__tracker__list_tickets", "input": {}, "error": False, "output": ""},
        {"name": "mcp__tracker__file_ticket", "input": {}, "error": True, "output": ""},
    ])
    assert k == {"commit_subjects": [], "commit_hashes": [], "changes": [], "notes": []}


def test_notes_changes_and_scratch_writes_are_told_apart():
    k = wo.classify_calls([
        {"name": "mcp__tracker__append_goal_note", "input": {}, "error": False, "output": ""},
        {"name": "mcp__tracker__file_ticket", "input": {}, "error": False, "output": ""},
        {"name": "Write", "input": {"file_path": "/home/u/tmp/scratch.py"}, "error": False, "output": ""},
        {"name": "Edit", "input": {"file_path": "/home/u/proj/NOTES.md"}, "error": False, "output": ""},
        {"name": "Edit", "input": {"file_path": "/home/u/proj/app.py"}, "error": False, "output": ""},
        {"name": "Bash", "input": {"command": "gh issue create -t x"}, "error": False, "output": ""},
    ], note_patterns=[r"NOTES\.md$"])
    assert k["notes"] == ["mcp__tracker__append_goal_note", "Edit"]
    assert k["changes"] == ["mcp__tracker__file_ticket", "Edit", "gh"]


# --- end to end against a real repo ---------------------------------------------------

def test_grades_landed_changed_noted_nothing(repo, tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    w1, w2, w3, w4, w5 = (T0 + timedelta(hours=h) for h in (1, 3, 5, 7, 9))

    # 1: commit on main during the session -> landed
    s = w1 - timedelta(minutes=8)
    sha = _commit(repo, "a.py", "fix: real work", s + timedelta(minutes=2))
    _session(logs, "s1", s, w1, [("Bash", {"command": 'git commit -q -m "fix: real work"'}, False, "")])
    # 2: commit on a branch that never merges -> changed
    s = w2 - timedelta(minutes=8)
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "b.py", "wip: side branch", s + timedelta(minutes=2))
    _git(repo, "checkout", "-q", "main")
    _session(logs, "s2", s, w2, [("Bash", {"command": "git commit -m 'wip: side branch'"}, False, "")])
    # 3: commit that only touches a notes file -> noted
    s = w3 - timedelta(minutes=8)
    _commit(repo, "NOTES.md", "notes: wake 3", s + timedelta(minutes=2))
    _session(logs, "s3", s, w3, [("Bash", {"command": "git commit -m 'notes: wake 3'"}, False, "")])
    # 4: read only -> nothing
    s = w4 - timedelta(minutes=8)
    _session(logs, "s4", s, w4, [("Read", {"file_path": "x"}, False, "")])
    # 5: same subject as wake 1 but the commit was refused -> nothing (no new commit)
    s = w5 - timedelta(minutes=8)
    _session(logs, "s5", s, w5, [("Bash", {"command": 'git commit -m "fix: real work"'}, True, "hook said no")])
    # a session that is not a wake is ignored
    (logs / "other.jsonl").write_text(json.dumps({"type": "user", "timestamp": _iso(w1),
                                                  "message": {"content": "hello"}}) + "\n",
                                      encoding="utf-8")

    events = _journal(tmp_path / "journal.jsonl",
                      [(w1, "code_changes"), (w2, "code_changes"), (w3, "goals"),
                       (w4, "news"), (w5, "news")])
    wakes = wo.wakes_from_events(events)
    assert len(wakes) == 5                      # failed and dry-run wakes are not graded
    wo.match_sessions(wakes, wo.find_sessions(str(logs)))
    wo.grade_wakes(wakes, [str(repo)], note_patterns=[r"NOTES\.md$"])
    assert [w["grade"] for w in wakes] == ["landed", "changed", "noted", "nothing", "nothing"]
    assert wakes[0]["commits"][0]["sha"] == sha[:10]

    s = wo.summarize_outcomes(wakes)
    assert s["grades"]["landed"] == 1 and s["landed_rate"] == 0.2
    assert s["changed_or_landed_rate"] == 0.4 and s["any_write_rate"] == 0.6
    assert s["by_source"]["code_changes"]["changed_or_landed_rate"] == 1.0
    text = wo.format_outcomes(s)
    assert "landed on main/master within 48h: 1 (20%)" in text and "code_changes" in text


def test_branch_commit_merged_later_lands_only_inside_the_window(repo, tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    end = T0 + timedelta(hours=1)
    s = end - timedelta(minutes=8)
    _git(repo, "checkout", "-q", "-b", "feat")
    _commit(repo, "f.py", "feat: merged later", s + timedelta(minutes=1))
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "g.py", "other: main moves", s + timedelta(minutes=2))
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge feat", "feat", when=end + timedelta(hours=72))
    _session(logs, "s1", s, end, [("Bash", {"command": "git commit -m 'feat: merged later'"}, False, "")])
    events = _journal(tmp_path / "journal.jsonl", [(end, "code_changes")])

    wakes = wo.wakes_from_events(events)
    wo.match_sessions(wakes, wo.find_sessions(str(logs)))
    wo.grade_wakes(wakes, [str(repo)], window_hours=48)
    assert wakes[0]["grade"] == "changed"        # merged 72h later: outside 48h
    wakes = wo.wakes_from_events(events)
    wo.match_sessions(wakes, wo.find_sessions(str(logs)))
    wo.grade_wakes(wakes, [str(repo)], window_hours=96)
    assert wakes[0]["grade"] == "landed"


def test_without_session_logs_the_time_window_estimate_is_labelled(repo, tmp_path):
    end = T0 + timedelta(hours=1)
    _commit(repo, "h.py", "someone's commit", end + timedelta(hours=2))
    events = _journal(tmp_path / "journal.jsonl", [(end, "goals"), (end + timedelta(days=5), "goals")])
    wakes = wo.wakes_from_events(events)
    wo.grade_wakes(wakes, [str(repo)])
    assert [w["grade"] for w in wakes] == ["landed", "nothing"]
    assert {w["basis"] for w in wakes} == {"time window (estimate)"}
    assert "over-count" in wo.format_outcomes(wo.summarize_outcomes(wakes))

    wakes = wo.wakes_from_events(events)
    wo.grade_wakes(wakes, [str(repo)], estimate=False)
    assert [w["grade"] for w in wakes] == ["unknown", "unknown"]


def test_briefing_name_in_the_journal_beats_time_matching(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    end = T0 + timedelta(hours=1)
    _session(logs, "right", end - timedelta(hours=3), end - timedelta(hours=2),
             [("mcp__t__file_ticket", {}, False, "")], briefing="zugamind_briefing_right.md")
    _session(logs, "near", end - timedelta(minutes=5), end, [], briefing="zugamind_briefing_near.md")
    wakes = [{"ts": end + timedelta(seconds=3), "briefing": "zugamind_briefing_right.md",
              "source": "x", "started": None, "harness": "h"}]
    wo.match_sessions(wakes, wo.find_sessions(str(logs)))
    assert wakes[0]["session"]["briefing"] == "zugamind_briefing_right.md"
    wo.grade_wakes(wakes, [])
    assert wakes[0]["grade"] == "changed"


def test_no_repo_still_counts_a_commit_that_ran(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    end = T0 + timedelta(hours=1)
    _session(logs, "s", end - timedelta(minutes=5), end,
             [("Bash", {"command": "git commit -m 'x'"}, False, "[main abc1234] x")])
    wakes = [{"ts": end + timedelta(seconds=3), "briefing": None, "source": "x",
              "started": None, "harness": "h"}]
    wo.match_sessions(wakes, wo.find_sessions(str(logs)))
    wo.grade_wakes(wakes, [])
    assert wakes[0]["grade"] == "changed" and wakes[0]["basis"] == "session log"


def test_discover_repos_skips_vendored_trees(tmp_path):
    for p in ("a", "b/c", "node_modules/d"):
        (tmp_path / p / ".git").mkdir(parents=True)
    found = [Path(r).relative_to(tmp_path).as_posix() for r in wo.discover_repos([str(tmp_path)])]
    assert found == ["a", "b/c"]
