"""Make the zugamind package importable two ways for the test suite:

  - package-form:  `from zugamind.scanners.world import hackernews`
  - bare-form:     `from cognition...`, `from gates...`, `from foundation...`

Bare-form imports mirror the internal convention used throughout the
zugamind package itself (every module does `from foundation.config import
X`, not `from zugamind.foundation.config import X`), so both the repo root
and the zugamind/ package dir go on sys.path.
"""
import os
import sys

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ZUGAMIND_PKG_DIR = os.path.join(_REPO_ROOT, "zugamind")

for _p in (_REPO_ROOT, _ZUGAMIND_PKG_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


@pytest.fixture(autouse=True)
def _isolate_live_data_dir(tmp_path, monkeypatch):
    """Safety net, not decoration: redirect EVERY module-level path derived
    from ENGINE_DIR/DATA_DIR to a per-test tmp dir, for every test, by
    default.

    On this machine `zugamind/data/` is not a scratch directory — it's the
    LIVE bugapc-claude-observer dogfood deployment's real runtime state
    (journal.jsonl, state.json, budget.json, ...), read and written by an
    actual autonomous process, mid an EXP-005 "value of wakes" observation
    window that runs through 2026-07-20 and is scored against that real
    journal. A test that forgets to patch some ENGINE_DIR-derived constant
    doesn't fail loud — it silently writes synthetic toy-scanner data into
    the real deployment's files, corrupting the exact data EXP-005 is being
    graded on.

    This is the same failure shape as the quiet-hours leak that hit
    EXP-002/003 AND unit tests in one day (2026-07-12, see run_exp001.py) —
    a test/experiment defaulting to real machine state instead of an
    isolated one. That lesson was "isolate every config seam"; this fixture
    is that discipline applied structurally, once, instead of per-test —
    added after `workspace_modules.PriorityGoalsModule.STATE_FILE` (a NEW
    persisted path, fixing the stale hours_stale bug) turned out to be a
    class attribute baked in at import time, which no per-test monkeypatch
    was isolating because the attribute didn't exist when those tests were
    written.

    A test that wants to exercise the REAL default path explicitly still
    can — call the function with an explicit path argument, or monkeypatch
    right back to the real constant — this fixture only changes what a test
    gets by NOT patching anything.
    """
    import act.command_actuator as _command_actuator
    import act.floor_calibration as _floor_calibration
    import cognition.workspace.workspace_actuator as _workspace_actuator
    import cognition.workspace.workspace_modules as _workspace_modules
    import continuity.journal as _journal
    import foundation.budget as _budget
    import foundation.config as _config
    import foundation.state as _state
    import scanners.scheduler as _scheduler
    import scanners.world.ai_labs as _ai_labs
    import scanners.world.github_issues as _github_issues
    import scanners.world.github_repo_events as _github_repo_events
    import scanners.world.hackernews as _hackernews

    engine_dir = tmp_path / "engine"
    data_dir = tmp_path / "data"
    cache_dir = data_dir / "scanner_cache"

    # ZUGAMIND_DATA_DIR: foundation.config.DATA_DIR reads this at import
    # time (already too late to matter, hence the direct attribute patches
    # below) — but scanners/world/reddit_ai.py deliberately reads it fresh
    # on every call ("stays standalone, without importing foundation"), so
    # the env var is the ONLY way to isolate that one.
    monkeypatch.setenv("ZUGAMIND_DATA_DIR", str(data_dir))

    # foundation.config's own module attributes — every ENGINE_DIR/DATA_DIR-
    # derived constant it defines, not just the two directories, because a
    # lazy `from foundation import config as _config; ...; _config.X` call
    # site (e.g. scanners/__init__.py's habituation cache) reads these
    # directly off the module and won't see a patched ENGINE_DIR/DATA_DIR
    # retroactively — X was already computed once, at config.py's own
    # import time.
    monkeypatch.setattr(_config, "ENGINE_DIR", engine_dir)
    monkeypatch.setattr(_config, "DATA_DIR", data_dir)
    # foundation/notify.py: a phone push or webhook set in the developer's
    # shell must never fire from a test run.
    for _var in ("ZUGAMIND_NTFY_TOPIC", "ZUGAMIND_NTFY_SERVER", "ZUGAMIND_NOTIFY_WEBHOOK",
                 "ZUGAMIND_NOTIFY_ON", "ZUGAMIND_DEVBOX_CONFIG"):
        monkeypatch.delenv(_var, raising=False)
    monkeypatch.setattr(_config, "STATE_FILE", engine_dir / "state.json")
    monkeypatch.setattr(_config, "BUDGET_FILE", engine_dir / "budget.json")
    monkeypatch.setattr(_config, "EVENT_LOG", engine_dir / "events.jsonl")
    monkeypatch.setattr(_config, "TRIGGERS_FILE", engine_dir / "triggers.json")
    monkeypatch.setattr(_config, "SEEN_TRIGGERS_FILE", engine_dir / "seen_triggers.json")
    # STOP_FILE was the one config path this fixture did not redirect, and
    # it is the one with a live consumer: stream/runner.py polls it every
    # second and shuts the daemon down when it appears. The daemon runs on
    # this box. A test that wrote a stop request without patching it first
    # would have stopped the real one. The tests that touch it today bring
    # their own fixture; this is so the next one does not have to know.
    monkeypatch.setattr(_config, "STOP_FILE", engine_dir / "stop.request")
    # PAUSE_FILE is STOP_FILE's mirror image, and it leaks the other way.
    # STOP_FILE unredirected let a TEST stop the live daemon; PAUSE_FILE
    # unredirected lets the LIVE DAEMON break the tests — it lives at the
    # package root (not under data/, so test_no_live_data_writes.py cannot
    # see it), and runner.run_cycle returns `{"paused": True}` before doing
    # anything the moment it exists. On 2026-09-08 the marker was present
    # during a wake and the suite reported 23 failures across tests/stream/
    # and tests/scripts/ on a tree that passed clean in a worktree — same
    # commit, same interpreter, no PAUSE. A woken session running the suite
    # to check its own work sees that red and concludes it broke something,
    # which is the worst possible moment for a false failure. The tests that
    # exercise the kill-switch deliberately still patch this themselves.
    monkeypatch.setattr(_config, "PAUSE_FILE", engine_dir / "PAUSE")

    # Modules that import one of the above BY VALUE (`from foundation.config
    # import BUDGET_FILE`) hold their own separate name binding — patching
    # foundation.config's attribute above does not reach it. Each such
    # module needs its own copy patched too. (This is exactly the gap that
    # let test_record_spend_deducts_and_bumps_call_counter silently
    # overwrite the real live budget.json on every pytest run since this
    # repo's initial release, until this fixture existed.)
    monkeypatch.setattr(_state, "ENGINE_DIR", engine_dir)
    monkeypatch.setattr(_state, "STATE_FILE", engine_dir / "state.json")
    monkeypatch.setattr(_journal, "JOURNAL_FILE", engine_dir / "journal.jsonl")
    monkeypatch.setattr(_budget, "ENGINE_DIR", engine_dir)
    monkeypatch.setattr(_budget, "BUDGET_FILE", engine_dir / "budget.json")
    monkeypatch.setattr(_workspace_actuator, "ENGINE_DIR", engine_dir)
    monkeypatch.setattr(_workspace_actuator, "CPPS_FILE", engine_dir / "workspace_cpps.jsonl")
    monkeypatch.setattr(_workspace_actuator, "ACTUATOR_STATE_FILE", engine_dir / "actuator_state.json")
    monkeypatch.setattr(_workspace_modules.PriorityGoalsModule, "STATE_FILE",
                        engine_dir / "priority_goals_state.json")
    monkeypatch.setattr(_command_actuator, "DEFAULT_HARNESS_CONFIG", data_dir / "harness.json")
    # The PACKAGE re-exports these, so `from act import DEFAULT_HARNESS_CONFIG`
    # and `from continuity import JOURNAL_FILE` each bind a SECOND copy that
    # patching the submodule attribute above never reaches. Same by-value
    # trap, one level up.
    import act as _act_pkg
    import continuity as _continuity_pkg
    if hasattr(_act_pkg, "DEFAULT_HARNESS_CONFIG"):
        monkeypatch.setattr(_act_pkg, "DEFAULT_HARNESS_CONFIG", data_dir / "harness.json")
    if hasattr(_continuity_pkg, "JOURNAL_FILE"):
        monkeypatch.setattr(_continuity_pkg, "JOURNAL_FILE", engine_dir / "journal.jsonl")
    # command_actuator does `from foundation.config import DATA_DIR`, a BY-VALUE
    # import, so patching _config.DATA_DIR above never reached it and
    # _briefing_dir() kept resolving to the LIVE deployment's
    # data/briefings. Proved 2026-08-29: one full-suite run left exactly one
    # new file there, from test_briefing_cleanup_failure_is_logged_not_swallowed
    # -- a test that DELIBERATELY fails the unlink. 77 had piled up. The env
    # var is belt-and-braces: _briefing_dir() checks it before DATA_DIR.
    monkeypatch.setattr(_command_actuator, "DATA_DIR", data_dir)
    monkeypatch.setenv("ZUGAMIND_BRIEFING_DIR", str(data_dir / "briefings"))
    monkeypatch.setattr(_floor_calibration, "STATE_FILE", data_dir / "floor_calibration.json")
    monkeypatch.setattr(_scheduler, "_LEDGER_PATH", cache_dir / "_source_ledger.json")
    monkeypatch.setattr(_ai_labs, "_CACHE_DIR", cache_dir)
    monkeypatch.setattr(_github_issues, "_CACHE_DIR", cache_dir)
    # Belt-and-suspenders alongside github_issues._cache_file()'s per-call
    # resolution (the real fix — see that module's docstring, fix 4): this
    # module attribute is inert now, but patching it here too means it can
    # never again silently point at the live cache if something starts
    # reading it directly.
    monkeypatch.setattr(_github_issues, "_CACHE_FILE", cache_dir / "github_issues.json")
    monkeypatch.setattr(_github_repo_events, "_CACHE_FILE", cache_dir / "github_repo_events.json")
    monkeypatch.setattr(_hackernews, "_CACHE_PATH", cache_dir / "hackernews.json")
