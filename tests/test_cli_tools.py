"""cli_tools.py — doctor / logs / budget / explain / verify (2026-08-29)."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import act.command_actuator as command_actuator
import act.floor_calibration as floor_calibration
import cli
import cognition.self_mod as _self_mod
import cli_tools
import continuity.journal as journal
import foundation.budget as budget
import foundation.config as config
import foundation.state as state_mod


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "JOURNAL_FILE", tmp_path / "journal.jsonl")
    monkeypatch.setattr(journal, "_appends_since_check", 0)
    monkeypatch.setattr(journal, "_tail_checked_for", None)
    monkeypatch.setattr(cli, "JOURNAL_FILE", tmp_path / "journal.jsonl")
    monkeypatch.setattr(cli, "PID_FILE", tmp_path / "daemon.pid")
    monkeypatch.setattr(config, "ENGINE_DIR", tmp_path)
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "PAUSE")
    monkeypatch.setattr(state_mod, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(state_mod, "ENGINE_DIR", tmp_path)
    monkeypatch.setattr(budget, "BUDGET_FILE", tmp_path / "budget.json")
    monkeypatch.setattr(budget, "ENGINE_DIR", tmp_path)
    monkeypatch.setattr(floor_calibration, "STATE_FILE", tmp_path / "floor_calibration.json")
    monkeypatch.setenv("ZUGAMIND_HARNESS_CONFIG", str(tmp_path / "harness.json"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return tmp_path


def _ns(**kw):
    return argparse.Namespace(**kw)


# --- report: the agent's account of its own work, judged before it is shown --------

def test_report_shows_the_suppression_reason_not_the_draft(data_dir, monkeypatch, capsys):
    """`zugamind report` is the one place the agent composes prose about its
    own work for a human. A draft the judge refuses must come back as WHY it
    was refused -- the draft itself stays in the journal for inspection."""
    import cognition.models.ollama as ollama_mod
    import gates.work_claim as work_claim_mod

    journal.append_event("harness_invocation", {
        "harness": "claude-code", "ok": True, "dry_run": False,
        "stdout": "ClickHouse is now in our stack.",
    })
    monkeypatch.setattr(work_claim_mod, "_recent_commits", lambda *a, **kw: [])
    monkeypatch.setattr(ollama_mod, "ollama_query",
                        lambda *a, **kw: "SUPPRESS\nClickHouse appears in no commit")

    rc = cli_tools.cmd_report(_ns(minutes=60, json=False))

    out = capsys.readouterr().out
    assert rc == 1
    # entity_grounding, not judge: the noun-side check is free, deterministic
    # and now runs BEFORE the model on the human-facing path, so it catches
    # "ClickHouse is now in our stack" -- a claim with no work-claim VERB --
    # without spending an inference (audit 2026-08-29).
    assert "SUPPRESSED" in out and "entity_grounding" in out
    assert "ClickHouse" in out
    assert "now in our stack" not in out
    kinds = [e["kind"] for e in journal.read_events(limit=50)]
    assert "report_suppressed" in kinds


def test_report_emits_the_composed_text_when_both_guards_allow(data_dir, monkeypatch, capsys):
    import cognition.models.ollama as ollama_mod

    journal.append_event("cycle", {"trigger_count": 1,
                                   "winner": {"source_module": "repo", "content": "issue #12"}})
    monkeypatch.setattr(ollama_mod, "ollama_query", lambda *a, **kw: "ALLOW\nfine")

    rc = cli_tools.cmd_report(_ns(minutes=60, json=False))

    out = capsys.readouterr().out
    assert rc == 0
    assert "1 cycle" in out and "repo" in out


def test_report_with_an_empty_window_says_so(data_dir, capsys):
    rc = cli_tools.cmd_report(_ns(minutes=60, json=False))
    assert rc == 0
    assert "nothing" in capsys.readouterr().out.lower()


# --- self-mod: the agent's own override file, under cooldown -------------------------

def test_a_human_at_the_cli_is_not_blocked_by_the_agents_cooldown(
        data_dir, monkeypatch, capsys):
    """The operator can always correct the agent.

    This used to refuse the second write with "cooling". One lock was doing
    two jobs -- bounding an autonomous loop that rewrites the agent's own
    system prompt, AND bounding the human fixing it -- so an agent proposal
    could leave a person unable to write a correction for 24h without
    deleting a sqlite file. Incident response should not require knowing
    that (Buga's ruling, 2026-08-29). The CLI passes ACTOR_HUMAN; the
    cooldown and the arming window now bind only the agent.
    """
    monkeypatch.setenv("ZUGAMIND_SELF_MOD_ENABLED", "true")
    from cognition import self_mod
    text_file = data_dir / "new_override.md"
    text_file.write_text("Prefer the smaller fix.", encoding="utf-8")

    rc1 = cli_tools.cmd_self_mod(_ns(facet="deliberative", text_file=str(text_file),
                                     why="reflection said so", evidence="reflection@1"))
    out1 = capsys.readouterr().out

    text_file.write_text("No, prefer the bigger fix.", encoding="utf-8")
    rc2 = cli_tools.cmd_self_mod(_ns(facet="deliberative", text_file=str(text_file),
                                     why="correcting myself", evidence="reflection@2"))
    out2 = capsys.readouterr().out

    assert rc1 == 0 and "applied" in out1
    assert rc2 == 0 and "applied" in out2, "a human must never be cooled out"
    assert self_mod.override_path("deliberative").read_text(
        encoding="utf-8") == "No, prefer the bigger fix."


def test_the_agent_is_still_cooled_after_a_human_write(data_dir, monkeypatch):
    """The mirror, and the reason the split is safe: exempting the human does
    not exempt the loop. The agent still gets one write per 24h."""
    monkeypatch.setenv("ZUGAMIND_SELF_MOD_ENABLED", "true")
    from cognition import self_mod
    self_mod.arm(now=1_000.0)

    first = self_mod.propose("deliberative", "agent line one", why="w",
                             actor=self_mod.ACTOR_AGENT, now=1_000.0)
    second = self_mod.propose("deliberative", "agent line two", why="w",
                              actor=self_mod.ACTOR_AGENT, now=1_000.0 + 60)

    assert first["applied"] is True
    assert second["applied"] is False and second["reason"] == "cooling"


# --- parse_when ----------------------------------------------------------------------

def test_parse_when_relative_and_today():
    now = datetime(2026, 8, 29, 12, 0, tzinfo=timezone.utc)
    assert cli_tools.parse_when("90m", now) == "2026-08-29T10:30:00+00:00"
    assert cli_tools.parse_when("2d", now) == "2026-08-27T12:00:00+00:00"
    assert cli_tools.parse_when("today", now) == "2026-08-29T00:00:00+00:00"
    assert cli_tools.parse_when("2026-08-29T11:00:00Z", now) == "2026-08-29T11:00:00+00:00"
    assert cli_tools.parse_when(None) is None


# --- budget ------------------------------------------------------------------------------

def test_budget_prints_the_ledger_against_the_cap(data_dir, capsys):
    b = budget.load_budget()
    budget.record_spend(b, "sonnet", cost=1.25)
    cli_tools.cmd_budget(_ns(json=False))
    out = capsys.readouterr().out
    assert "spent: $1.2500" in out and "sonnet=1" in out and "cap:" in out


def test_budget_json_is_the_ledgers_own_shape(data_dir, capsys):
    cli_tools.cmd_budget(_ns(json=True))
    data = json.loads(capsys.readouterr().out)
    assert {"month", "spent", "remaining", "calls", "cap"} <= set(data)


# --- logs ----------------------------------------------------------------------------------

def _seed(monkeypatch, n=5):
    for i in range(n):
        monkeypatch.setattr(journal, "now_iso", lambda i=i: f"2026-08-29T0{i}:00:00+00:00")
        journal.append_event("cycle", {"winner": {"source_module": f"m{i}", "content": "c", "salience": 0.5}, "bids": []})
        journal.append_event("alarm", {"detail": f"alarm {i}"})


def test_logs_last_n_and_kind_filter(data_dir, monkeypatch, capsys):
    _seed(monkeypatch)
    cli_tools.cmd_logs(_ns(n=3, since=None, until=None, kind="alarm", json=False, follow=False))
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 3 and all("ALARM: alarm" in l for l in lines)
    assert lines[-1].endswith("alarm 4")


def test_logs_since_until_and_json(data_dir, monkeypatch, capsys):
    _seed(monkeypatch)
    cli_tools.cmd_logs(_ns(n=0, since="2026-08-29T01:30:00+00:00", until="2026-08-29T03:30:00+00:00",
                           kind=None, json=True, follow=False))
    rows = [json.loads(l) for l in capsys.readouterr().out.strip().splitlines()]
    assert [r["ts"][11:13] for r in rows] == ["02", "02", "03", "03"]


def test_logs_reads_across_segments(data_dir, monkeypatch, capsys):
    (data_dir / "journal.1.jsonl").write_text('{"ts": "2026-08-28T00:00:00+00:00", "kind": "cycle_error", "error": "old"}\n', encoding="utf-8")
    _seed(monkeypatch, 1)
    cli_tools.cmd_logs(_ns(n=0, since=None, until=None, kind=None, json=False, follow=False))
    out = capsys.readouterr().out
    assert "CYCLE ERROR: old" in out and "alarm 0" in out


# --- doctor --------------------------------------------------------------------------------

def test_doctor_on_an_empty_install_fails_on_config_and_exits_1(data_dir, capsys):
    rc = cli_tools.cmd_doctor(_ns(fix=False, json=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] harness config" in out and "examples/harness-configs" in out
    assert "[WARN] ANTHROPIC_API_KEY" in out
    assert "[OK  ] data dir" in out


def test_doctor_with_a_sane_config_passes(data_dir, monkeypatch, capsys):
    import sys
    (data_dir / "harness.json").write_text(json.dumps([{
        "name": "h", "command": [sys.executable, "-c", "print(open('{briefing_file}').read())"],
        "enabled": True, "wake_modules": ["repo_issues"]}]), encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-NOT-REAL")
    monkeypatch.setattr(cli_tools, "_ollama_check", lambda: (True, "reachable, model installed"))
    rc = cli_tools.cmd_doctor(_ns(fix=False, json=True))
    checks = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert all(c["level"] != "FAIL" for c in checks)
    assert any(c["check"] == "harness h command" and c["level"] == "OK" for c in checks), json.dumps(checks, indent=1)


def test_doctor_flags_unknown_wake_modules_and_missing_placeholder(data_dir, monkeypatch, capsys):
    import sys
    (data_dir / "harness.json").write_text(json.dumps([{
        "name": "h", "command": [sys.executable, "-c", "pass"], "enabled": True, "wake_modules": ["nope"]}]),
        encoding="utf-8")
    monkeypatch.setattr(cli_tools, "_ollama_check", lambda: (True, "ok"))
    cli_tools.cmd_doctor(_ns(fix=False, json=False))
    out = capsys.readouterr().out
    assert "unknown module(s) ['nope']" in out and "no {briefing_file} placeholder" in out


def test_doctor_reports_torn_and_malformed_journal(data_dir, monkeypatch, capsys):
    (data_dir / "journal.jsonl").write_bytes(b'{"ts": "t", "kind": "cycle"}\n}\n{"ts": "t2", "ki')
    monkeypatch.setattr(cli_tools, "_ollama_check", lambda: (True, "ok"))
    cli_tools.cmd_doctor(_ns(fix=False, json=False))
    out = capsys.readouterr().out
    assert "torn tail" in out and "malformed line(s)" in out


def test_doctor_fix_removes_a_stale_pid_file(data_dir, monkeypatch, capsys):
    (data_dir / "daemon.pid").write_text("999999999", encoding="utf-8")
    monkeypatch.setattr(cli, "_pid_alive", lambda pid: False)
    monkeypatch.setattr(cli_tools, "_ollama_check", lambda: (True, "ok"))
    cli_tools.cmd_doctor(_ns(fix=False, json=False))
    assert "stale PID file" in capsys.readouterr().out
    cli_tools.cmd_doctor(_ns(fix=True, json=False))
    assert "removed" in capsys.readouterr().out and not (data_dir / "daemon.pid").exists()


def test_doctor_warns_when_paused_and_at_ceiling(data_dir, monkeypatch, capsys):
    (data_dir / "PAUSE").write_text("", encoding="utf-8")
    (data_dir / "floor_calibration.json").write_text(json.dumps({"h": {"samples": [0.99] * 20, "floor": 0.9}}), encoding="utf-8")
    monkeypatch.setattr(cli_tools, "_ollama_check", lambda: (True, "ok"))
    cli_tools.cmd_doctor(_ns(fix=False, json=False))
    out = capsys.readouterr().out
    assert "[WARN] pause" in out and "AT CEILING" in out


# --- explain ---------------------------------------------------------------------------------

def test_explain_last_cycle_and_what_followed(data_dir, monkeypatch, capsys):
    monkeypatch.setattr(command_actuator, "load_harness_configs", lambda *a, **kw: [])
    journal.append_event("cycle", {"winner": {"source_module": "repo_issues", "content": "#7 bug", "salience": 0.66,
                                              "context": {"raw_salience": 0.5}, "runner_up_module": "world_signals"},
                                   "bids": [{"module": "repo_issues", "salience": 0.66}, {"module": "world_signals", "salience": 0.3}]})
    journal.append_event("harness_invocation", {"harness": "claude-code", "ok": True})
    journal.append_event("cycle", {"winner": None, "bids": []})
    lines = cli_tools.explain_cycle("last")
    text = "\n".join(lines)
    assert "winner: repo_issues" in text and "the module bid 0.500" in text and "raised" in text
    assert "runner-up: world_signals" in text
    assert "wake: claude-code ok" in text


def test_explain_names_the_gate_verdict(data_dir, monkeypatch):
    monkeypatch.setattr(command_actuator, "load_harness_configs", lambda *a, **kw: [
        {"name": "cc", "enabled": True, "wake_modules": ["code_changes"], "command": ["x"]},
        {"name": "other", "enabled": True, "wake_modules": ["knowledge"], "command": ["x"]},
    ])
    monkeypatch.setattr(journal, "_wake_gate_hints", lambda module, harnesses: [("cc", 0.57, "raw"), ("other", 0.3, "modulated")])
    journal.append_event("cycle", {"winner": {"source_module": "code_changes", "content": "c", "salience": 0.224,
                                              "context": {"raw_salience": 0.32}}, "bids": []})
    journal.append_event("wake_filtered", {"winner_module": "code_changes", "salience": 0.224})
    text = "\n".join(cli_tools.explain_cycle("last"))
    assert "gate cc: raw 0.320 < floor 0.570 (short by 0.250) -> cannot wake" in text
    assert "gate other: module filter ['knowledge'] does not include code_changes -> cannot wake" in text
    assert "filtered: code_changes 0.224 — no enabled harness accepted it" in text


def test_summarize_event_covers_every_journaled_kind_without_raising():
    for kind in cli_tools._EVENT_KINDS:
        line = cli_tools.summarize_event({"ts": "t", "kind": kind})
        assert isinstance(line, str) and line


def test_doctor_names_the_data_dir_first(data_dir, monkeypatch, capsys):
    monkeypatch.setattr(cli_tools, "_ollama_check", lambda: (True, "ok"))
    cli_tools.cmd_doctor(_ns(fix=False, json=False))
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith("[OK  ] data dir:") and str(data_dir) in first


def test_explain_with_no_cycles(data_dir):
    assert cli_tools.explain_cycle("last") == ["no cycle with a winner in the journal yet"]


# --- verify + registration --------------------------------------------------------------------

def test_all_tools_are_registered_in_the_main_parser(monkeypatch, capsys):
    for name in ("doctor", "logs", "budget", "explain", "verify"):
        with pytest.raises(SystemExit) as e:
            cli.main([name, "--help"])
        assert e.value.code == 0
        assert name in capsys.readouterr().out


def test_render_markdown_handles_headings_bullets_and_inline():
    out = cli.render_markdown("# Title\n- item with **bold** and `code`\nplain", width=60)
    assert "Title" in out and "item with" in out and "plain" in out
    assert "**" not in out and "`" not in out


# --- 0.8.2: init + receipts (setup in one command, your own wakes-vs-cron number) ----------

def test_bundled_harness_configs_match_the_examples_folder():
    # The package ships copies so `pip install` users can run init; they must not drift.
    pkg = Path(cli_tools.__file__).resolve().parent / "harness_configs"
    ex = Path(cli_tools.__file__).resolve().parent.parent / "examples" / "harness-configs"
    names = sorted(p.name for p in pkg.glob("*.json"))
    assert names == sorted(p.name for p in ex.glob("*.json")) and "claude-code.json" in names
    for n in names:
        assert (pkg / n).read_bytes() == (ex / n).read_bytes(), n


def test_init_writes_a_disabled_config_and_doctor_stops_failing_on_it(data_dir, capsys):
    rc = cli_tools.cmd_init(_ns(harness="claude-code", enable=False, force=False))
    assert rc == 0
    cfg = json.loads((data_dir / "harness.json").read_text(encoding="utf-8"))
    assert [c["name"] for c in cfg] == ["claude-code"] and cfg[0]["enabled"] is False
    capsys.readouterr()
    cli_tools.cmd_doctor(_ns(fix=False, json=False))
    assert "[FAIL] harness config" not in capsys.readouterr().out


def test_init_keeps_other_harnesses_and_refuses_to_clobber_without_force(data_dir, capsys):
    (data_dir / "harness.json").write_text(json.dumps([{"name": "mine", "command": ["x"]}]), encoding="utf-8")
    assert cli_tools.cmd_init(_ns(harness="codex", enable=True, force=False)) == 0
    names = [c["name"] for c in json.loads((data_dir / "harness.json").read_text(encoding="utf-8"))]
    assert names == ["mine", "codex"]
    assert cli_tools.cmd_init(_ns(harness="codex", enable=False, force=False)) == 1
    assert "--force" in capsys.readouterr().out
    assert cli_tools.cmd_init(_ns(harness="codex", enable=False, force=True)) == 0
    cfg = json.loads((data_dir / "harness.json").read_text(encoding="utf-8"))
    assert [c["name"] for c in cfg] == ["mine", "codex"] and cfg[1]["enabled"] is False


def test_init_rejects_an_unknown_harness(data_dir, capsys):
    assert cli_tools.cmd_init(_ns(harness="nope", enable=False, force=False)) == 1
    assert "claude-code" in capsys.readouterr().out
    assert not (data_dir / "harness.json").exists()


def test_receipts_counts_wakes_against_a_cron(data_dir, capsys):
    lines = []
    for day in (1, 2):
        for h in range(3):
            lines.append({"ts": f"2026-12-0{day}T0{h}:00:00+00:00", "kind": "cycle"})
    lines.append({"ts": "2026-12-01T05:00:00+00:00", "kind": "harness_invocation", "ok": True})
    lines.append({"ts": "2026-12-01T06:00:00+00:00", "kind": "harness_invocation", "ok": False})
    lines.append({"ts": "2026-12-01T07:00:00+00:00", "kind": "harness_invocation", "ok": True, "dry_run": True})
    lines.append({"ts": "2026-12-02T05:00:00+00:00", "kind": "wake_filtered"})
    (data_dir / "journal.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    assert cli_tools.cmd_receipts(_ns(cron_minutes=30, journal=None, transcripts=None, json=True)) == 0
    s = json.loads(capsys.readouterr().out)
    assert s["days_running"] == 2 and s["cycles"] == 6
    assert s["wakes_ok"] == 1 and s["wakes_failed"] == 1      # the dry run is not a wake
    assert s["cron_wakes"] == 96 and s["days_with_zero_wakes"] == 1 and s["held_by_floor"] == 1


def test_receipts_on_an_empty_journal_says_so(data_dir, capsys):
    assert cli_tools.cmd_receipts(_ns(cron_minutes=30, journal=None, transcripts=None, json=False)) == 0
    assert "no cycles" in capsys.readouterr().out


def test_receipts_outcomes_grades_from_a_repo_window(data_dir, tmp_path, capsys):
    import shutil
    import subprocess
    if shutil.which("git") is None:
        pytest.skip("needs git")
    repo = tmp_path / "r"
    repo.mkdir()
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_AUTHOR_DATE": "2026-12-01T07:00:00+00:00",
           "GIT_COMMITTER_DATE": "2026-12-01T07:00:00+00:00"}
    import os
    env = dict(os.environ, **env)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
    (repo / "f").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "f"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "work"], check=True, env=env)
    lines = [{"ts": "2026-12-01T04:00:00+00:00", "kind": "cycle",
              "winner": {"source_module": "goals"}},
             {"ts": "2026-12-01T05:00:00+00:00", "kind": "harness_invocation", "ok": True}]
    (data_dir / "journal.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n",
                                            encoding="utf-8")
    assert cli_tools.cmd_receipts(_ns(cron_minutes=30, journal=None, transcripts=None, json=True,
                                      outcomes=True, repo=[str(repo)], window_hours=48.0,
                                      note_pattern=None)) == 0
    s = json.loads(capsys.readouterr().out)
    assert s["outcomes"]["grades"]["landed"] == 1
    assert s["outcomes"]["basis"] == {"time window (estimate)": 1}
    assert cli_tools.cmd_receipts(_ns(cron_minutes=30, journal=None, transcripts=None, json=False,
                                      outcomes=True, repo=None, window_hours=48.0,
                                      note_pattern=None)) == 0
    assert "give --transcripts and/or --repo" in capsys.readouterr().out
