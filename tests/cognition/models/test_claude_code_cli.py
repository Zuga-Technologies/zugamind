"""cognition/models/claude_code_cli.py: paid tiers through `claude -p` (0.9.3).

Offline: a fake `claude` records what it was given. Checked: no tools, no
MCP, no settings, no session saved; the prompt goes on stdin; the API key
and auth token never reach the child; it runs in an empty temp dir that is
removed; every failure returns None without raising; the budget gate still
refuses when the cap is spent and still records each call's cost.

One opt-in live test (ZUGAMIND_LIVE_CLAUDE_CLI=1) makes a real call through
the signed-in CLI. It is not in the default suite.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest

import foundation.budget as budget
import gates.action_gate as action_gate
from cognition.models import claude_code_cli as ccc

OK_JSON = {"type": "result", "subtype": "success", "is_error": False, "result": "ship it",
           "total_cost_usd": 0.0012, "usage": {"input_tokens": 600, "output_tokens": 5},
           "modelUsage": {"claude-haiku-4-5": {"costUSD": 0.0012}}}


class _Calls(list):
    reply: dict


@pytest.fixture()
def fake_run(monkeypatch):
    """Replace subprocess.run in the module; returns the list of captured calls."""
    calls = _Calls()
    reply = {"stdout": json.dumps(OK_JSON), "returncode": 0, "raise": None}

    def run(argv, **kw):
        calls.append({"argv": argv, **kw, "cwd_listing": os.listdir(kw["cwd"]),
                      "cwd_exists_during": os.path.isdir(kw["cwd"])})
        if reply["raise"]:
            raise reply["raise"]
        return SimpleNamespace(returncode=reply["returncode"], stdout=reply["stdout"], stderr="")
    monkeypatch.setattr(ccc.subprocess, "run", run)
    monkeypatch.setattr(ccc, "claude_executable", lambda: "/usr/bin/claude")
    calls.reply = reply
    return calls


@pytest.fixture()
def calls(fake_run):
    return fake_run


def test_locked_down_argv_stdin_prompt_and_clean_env(calls, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-test-not-real")
    monkeypatch.setenv("KEEP_ME", "1")
    usage = {}
    out = ccc.query_claude_code_cli("decide this", "claude-haiku-4-5", system="be terse",
                                    usage_out=usage)
    assert out == "ship it"
    (c,) = calls
    argv = c["argv"]
    assert argv[argv.index("--tools") + 1] == ""                  # no tools at all
    assert argv[argv.index("--setting-sources") + 1] == ""        # no settings, no hooks
    for flag in ("-p", "--strict-mcp-config", "--no-session-persistence",
                 "--disable-slash-commands"):
        assert flag in argv
    assert argv[argv.index("--model") + 1] == "claude-haiku-4-5"
    assert argv[argv.index("--system-prompt") + 1] == "be terse"
    assert "decide this" not in " ".join(argv) and c["input"] == "decide this"
    assert "ANTHROPIC_API_KEY" not in c["env"] and "ANTHROPIC_AUTH_TOKEN" not in c["env"]
    assert c["env"]["KEEP_ME"] == "1"
    assert c["cwd_listing"] == [] and c["cwd_exists_during"] and not os.path.exists(c["cwd"])
    assert "--dangerously-skip-permissions" not in argv
    assert usage["cost_usd"] == pytest.approx(0.0012) and usage["model"] == "claude-haiku-4-5"
    assert usage["backend"] == "claude_code_cli"


@pytest.mark.parametrize("stdout,code", [
    ("not json", 0),
    (json.dumps({**OK_JSON, "is_error": True}), 1),
    (json.dumps({**OK_JSON, "subtype": "error_max_turns"}), 0),
    (json.dumps({**OK_JSON, "result": "   "}), 0),
    ("[]", 0),
])
def test_failures_return_none(calls, stdout, code):
    calls.reply.update(stdout=stdout, returncode=code)
    assert ccc.query_claude_code_cli("p", "m") is None


def test_a_failed_call_still_reports_its_cost(calls):
    calls.reply.update(stdout=json.dumps({**OK_JSON, "is_error": True}), returncode=1)
    usage = {}
    assert ccc.query_claude_code_cli("p", "m", usage_out=usage) is None
    assert usage["cost_usd"] == pytest.approx(0.0012)   # the gate records billed-but-failed calls


@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired("claude", 1), OSError("boom"),
                                 PermissionError("no")])
def test_timeouts_and_os_errors_never_raise(calls, exc):
    calls.reply["raise"] = exc
    assert ccc.query_claude_code_cli("p", "m") is None


def test_no_cli_found_returns_none(monkeypatch):
    monkeypatch.setattr(ccc, "claude_executable", lambda: None)
    assert ccc.query_claude_code_cli("p", "m") is None


def test_explicit_cli_path_must_exist(monkeypatch, tmp_path):
    monkeypatch.setenv("ZUGAMIND_CLAUDE_CLI", str(tmp_path / "nope"))
    assert ccc.claude_executable() is None
    real = tmp_path / "claude"
    real.write_text("", encoding="utf-8")
    monkeypatch.setenv("ZUGAMIND_CLAUDE_CLI", str(real))
    assert ccc.claude_executable() == str(real)


def test_a_real_subprocess_with_a_fake_cli(tmp_path, monkeypatch):
    """End to end through a real child process (and cmd.exe on Windows)."""
    log = tmp_path / "seen.json"
    script = tmp_path / "fake_claude.py"
    script.write_text(textwrap.dedent(f"""
        import json, os, sys
        json.dump({{"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd(),
                    "key": "ANTHROPIC_API_KEY" in os.environ}}, open({str(log)!r}, "w"))
        sys.stdout.write({json.dumps(OK_JSON)!r})
    """), encoding="utf-8")
    if sys.platform == "win32":
        exe = tmp_path / "claude.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        exe = tmp_path / "claude"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    monkeypatch.setenv("ZUGAMIND_CLAUDE_CLI", str(exe))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    assert ccc.query_claude_code_cli("hello there", "claude-haiku-4-5") == "ship it"
    seen = json.loads(log.read_text(encoding="utf-8"))
    assert seen["stdin"] == "hello there" and seen["key"] is False
    assert seen["argv"][seen["argv"].index("--tools") + 1] == ""
    assert seen["argv"][seen["argv"].index("--model") + 1] == "claude-haiku-4-5"


# --- the budget gate around it -------------------------------------------------------

@pytest.fixture()
def real_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "BUDGET_FILE", tmp_path / "budget.json")
    monkeypatch.setattr(budget, "ENGINE_DIR", tmp_path)
    monkeypatch.setattr(action_gate, "_resolve_budget_helpers",
                        lambda: (budget.can_spend, budget.record_spend, budget.load_budget))
    monkeypatch.setattr(action_gate, "_idempotency_cache", {})
    monkeypatch.setenv("ZUGAMIND_CLAUDE_BACKEND", "claude_code_cli")
    return tmp_path / "budget.json"


def test_gate_routes_to_the_cli_and_records_its_cost(real_budget, calls):
    r = action_gate.escalate_for_action({"kind": "decide", "summary": "cli cost", "tier": "haiku",
                                         "caller": "test"})
    assert r["ok"] is True and r["response"] == "ship it"
    assert len(calls) == 1
    led = json.loads(real_budget.read_text(encoding="utf-8"))
    assert led["spent"] == pytest.approx(0.0012) and led["calls"]["haiku"] == 1


def test_gate_refuses_before_the_cli_when_the_cap_is_spent(real_budget, calls, monkeypatch):
    monkeypatch.setattr(action_gate, "_resolve_budget_helpers",
                        lambda: ((lambda b, t: False), budget.record_spend, budget.load_budget))
    r = action_gate.escalate_for_action({"kind": "decide", "summary": "broke", "tier": "haiku",
                                         "caller": "test"})
    assert r["ok"] is False and r["reason"] == "budget_exhausted"
    assert calls == []                                       # fail closed: the CLI never ran


def test_backend_switch(monkeypatch, caplog):
    monkeypatch.setenv("ZUGAMIND_CLAUDE_BACKEND", "claude_code_cli")
    assert action_gate._resolve_claude_caller() is ccc.query_claude_code_cli
    monkeypatch.delenv("ZUGAMIND_CLAUDE_BACKEND")
    from cognition.models.claude import query_claude_api
    assert action_gate._resolve_claude_caller() is query_claude_api
    monkeypatch.setenv("ZUGAMIND_CLAUDE_BACKEND", "typo")
    assert action_gate._resolve_claude_caller() is query_claude_api
    assert "unknown ZUGAMIND_CLAUDE_BACKEND" in caplog.text


# --- live proof (opt-in) -------------------------------------------------------------

@pytest.mark.skipif(os.environ.get("ZUGAMIND_LIVE_CLAUDE_CLI") != "1",
                    reason="live call through your signed-in `claude`; set ZUGAMIND_LIVE_CLAUDE_CLI=1")
def test_live_call_through_the_signed_in_cli(real_budget, monkeypatch):
    monkeypatch.setattr(ccc, "REASONING_TIMEOUT", 120)
    r = action_gate.escalate_for_action({
        "kind": "decide", "tier": "haiku", "caller": "live-proof",
        "summary": "Reply with exactly the word: confirmed"})
    assert r["ok"] is True, r
    assert "confirmed" in r["response"].lower()
    led = json.loads(real_budget.read_text(encoding="utf-8"))
    assert led["calls"]["haiku"] == 1 and led["spent"] > 0
    print(f"\nLIVE: model={r['model']} cost(list price)={r['cost']:.5f} response={r['response'][:60]!r}")
