#!/usr/bin/env python3
"""Example Claude Code hook — feed ZugaMind's findings into a session as
context, not as an interruption.

Not part of the ZugaMind package. This is a worked example of the OTHER
half of the wake path: instead of (or alongside) ZugaMind spawning a
brand-new headless session when something crosses its attention floor,
this hook lets an ALREADY-OPEN Claude Code session pick up whatever
ZugaMind has found since you last looked — automatically, at the start of
a session or on your next prompt, without you asking.

What this does NOT do: interrupt you mid-session while you're doing
nothing. Claude Code hooks fire on Claude Code's own lifecycle events
(a session starting, you submitting a prompt) — not on a timer, not the
instant a scanner fires. This surfaces on the next thing you type or the
next session you open, not the second something happens. That's an
honest tradeoff, not a bug.

Supports two hook events, each with its OWN correct output contract
(they are NOT interchangeable — verify against your Claude Code version
if this ever stops matching):

    SessionStart        stdout is JSON:
                         {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                  "additionalContext": "..."}}
    UserPromptSubmit     stdout is PLAIN TEXT, prepended as additional
                         context before your actual prompt.

Wire it into your own project's `.claude/settings.json`:

    {
      "hooks": {
        "SessionStart": [{"hooks": [{"type": "command",
            "command": "python /path/to/zugamind_context.py session-start"}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command",
            "command": "python /path/to/zugamind_context.py user-prompt-submit"}]}]
      }
    }

Configuration (env):
    ZUGAMIND_DATA_DIR    where journal.jsonl lives (same var the rest of
                         the package uses). Defaults to ./data relative
                         to wherever ZugaMind itself is installed — set
                         this explicitly if your hook runs from a
                         different cwd than your ZugaMind deployment.
    ZUGAMIND_HOOK_MAX_ITEMS   cap on how many new findings to surface in
                              one injection. Default 3 — this is meant to
                              be a nudge, not a dump.

SessionStart uses no cursor: it shows findings from the last
ZUGAMIND_HOOK_WINDOW_HOURS (default 12), because a new session never has a
cursor and the catch-up below re-showed old findings to every new session.

UserPromptSubmit cursor (what counts as "new since last time") is a byte offset into
journal.jsonl, persisted PER SESSION to
<data_dir>/engine/hook_cursors/<session_id>.json — one cursor file per
open session, not one shared file. This matters: with a single shared
cursor, two sessions open at once would race — whichever sends a prompt
first consumes the finding and the second session's next prompt would
silently find nothing, even though it never actually saw it. Per-session
cursors mean every open session gets every finding on its own next
prompt, independent of what any other open session already consumed.
`session_id` comes from the hook's own stdin payload (Claude Code always
includes it); a payload missing it (shouldn't happen, defensive only)
falls back to a shared `_default.json` cursor rather than crashing.

Stdlib only. Fails silent and exits 0 on any error — a broken hook must
never block you from using Claude Code.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DATA_DIR = Path(os.environ.get("ZUGAMIND_DATA_DIR")
                  or Path(__file__).resolve().parent.parent.parent / "zugamind" / "data")
_JOURNAL = _DATA_DIR / "engine" / "journal.jsonl"
_CURSOR_DIR = _DATA_DIR / "engine" / "hook_cursors"
_MAX_ITEMS = int(os.environ.get("ZUGAMIND_HOOK_MAX_ITEMS", "3"))

_INTERESTING_KINDS = {"harness_invocation", "alarm"}

# SessionStart shows only findings from the last N hours, with no cursor.
# A cursor is per session id and a new session never has one, so the old
# session-start path always fell into the "first-ever prompt" catch-up and
# showed the newest 3 findings in the WHOLE journal under a "since you last
# checked" heading -- every new session re-showed what the last one already
# saw (2026-12-14, BugaPC: day-old "nothing changed" wakes, 284 cursor files
# each read once). A time window is true for every session, needs no state,
# and cannot race between tabs opened at once.
_WINDOW_HOURS = float(os.environ.get("ZUGAMIND_HOOK_WINDOW_HOURS", "12"))


def _read_stdin_json() -> dict[str, Any]:
    try:
        raw = sys.stdin.read()
        return json.loads(raw) if raw.strip() else {}
    except Exception:
        return {}


# One cursor file per Claude Code session id, and a session id is never
# reused -- so this directory grew by one file per session, forever, with
# nothing ever removing them (203 files by 2026-08-29). Each is ~19 bytes, so
# the cost is inodes and clutter rather than disk, but "grows without bound"
# is still the property you do not want in a data dir nobody looks at.
# A cursor is a read offset into the journal: losing a dead session's cursor
# costs nothing, because that session will never read again.
_CURSOR_MAX_AGE_SEC = float(os.environ.get("ZUGAMIND_CURSOR_MAX_AGE_SEC", str(14 * 86400)))


def _prune_cursors() -> None:
    """Drop cursors untouched for longer than the max age. Never raises."""
    try:
        cutoff = time.time() - _CURSOR_MAX_AGE_SEC
        for entry in _CURSOR_DIR.iterdir():
            if entry.suffix != ".json":
                continue
            try:
                if entry.stat().st_mtime < cutoff:
                    entry.unlink()
            except OSError:
                continue
    except OSError:
        pass  # directory missing or unreadable — nothing to prune


def _cursor_file(session_id: str) -> Path:
    safe_id = "".join(c for c in session_id if c.isalnum() or c in "-_") or "_default"
    _prune_cursors()
    return _CURSOR_DIR / f"{safe_id}.json"


def _load_cursor(cursor_file: Path) -> int:
    try:
        if cursor_file.exists():
            return int(json.loads(cursor_file.read_text(encoding="utf-8")).get("offset", 0))
    except Exception:
        pass
    return 0


def _save_cursor(cursor_file: Path, offset: int) -> None:
    try:
        cursor_file.parent.mkdir(parents=True, exist_ok=True)
        cursor_file.write_text(json.dumps({"offset": offset}), encoding="utf-8")
    except Exception:
        pass


def _scan_from(offset: int) -> tuple[list[dict], int]:
    findings: list[dict] = []
    with open(_JOURNAL, encoding="utf-8") as f:
        f.seek(offset)
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if ev.get("kind") in _INTERESTING_KINDS:
                findings.append(ev)
        new_offset = f.tell()
    return findings, new_offset


def _new_findings(cursor_file: Path) -> tuple[list[dict], int]:
    """Return (findings since this session's saved cursor, new cursor offset).

    First-ever prompt in THIS session (no cursor file yet): shows a bounded
    "catch-up" of the last _MAX_ITEMS findings in the whole journal,
    regardless of when they happened — a session opened AFTER something was
    found should still see it. This is a full scan from offset 0 capped to
    the tail, not "everything since the beginning" (that's what "bounded"
    buys you: recency, not a full-history dump). Every later prompt in this
    same session only sees genuinely NEW findings since its own last check.
    """
    if not _JOURNAL.exists():
        return [], 0

    size = _JOURNAL.stat().st_size
    if not cursor_file.exists():
        all_findings, _ = _scan_from(0)
        return all_findings[-_MAX_ITEMS:], size

    offset = _load_cursor(cursor_file)
    if offset > size:
        offset = 0  # journal was rotated/truncated — start fresh rather than crash

    return _scan_from(offset)


def _parse_ts(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _recent_findings(hours: float, now: datetime | None = None) -> list[dict]:
    """Findings whose ts falls in the last `hours`, oldest first. A record with
    no readable ts is skipped: it cannot honestly be shown as recent."""
    if not _JOURNAL.exists():
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = now.timestamp() - hours * 3600
    findings, _ = _scan_from(0)
    recent = []
    for ev in findings:
        dt = _parse_ts(ev.get("ts"))
        if dt is not None and dt.timestamp() >= cutoff:
            recent.append(ev)
    return recent


def _failure_reason(ev: dict) -> str:
    """One-line why for a failed harness_invocation, built from whichever
    fields the runner recorded. Nothing here is load-bearing for control flow —
    it exists so a reader can tell a 900-second kill apart from a 500 from the
    API, instead of seeing the same blank line for both."""
    if ev.get("error") == "timeout":
        killed = " (killed)" if ev.get("killed_tree") else ""
        secs = ev.get("timeout_sec")
        after = f" after {secs}s" if secs else ""
        return f"timed out{after}{killed} — no output produced"
    detail = (ev.get("stdout") or ev.get("stderr") or "").strip().replace("\n", " ")
    rc = ev.get("returncode")
    prefix = f"exit {rc}" if rc is not None else (ev.get("failure_reason") or "failed")
    return f"{prefix} — {detail[:200]}" if detail else prefix


def _format_findings(findings: list[dict], more_label: str = "since last check") -> str:
    # Show the NEWEST _MAX_ITEMS (findings arrive oldest first); the count line
    # covers the older ones. Taking the head showed the oldest of a backlog.
    lines = []
    for ev in findings[-_MAX_ITEMS:]:
        kind = ev.get("kind")
        ts = ev.get("ts", "")
        if kind == "alarm":
            lines.append(f"- [{ts}] alarm: {ev.get('detail', '')[:200]}")
        elif kind == "harness_invocation":
            harness = ev.get("harness", "?")
            stdout = (ev.get("stdout") or "").strip().replace("\n", " ")
            # A failed invocation is NOT a result. Both failure shapes used to
            # read as findings: a timed-out child (stdout "") rendered as a bare
            # "wake result:" -- indistinguishable from a wake that ran and had
            # nothing to say -- and an API error rendered its own error text as
            # though that were the wake's conclusion. Default True so records
            # written before `ok` existed keep their old formatting.
            if ev.get("ok", True):
                lines.append(f"- [{ts}] wake result ({harness}): {stdout[:250]}")
            else:
                lines.append(f"- [{ts}] wake FAILED ({harness}): {_failure_reason(ev)}")
    if len(findings) > _MAX_ITEMS:
        lines.append(f"- (+{len(findings) - _MAX_ITEMS} older {more_label})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    mode = argv[0] if argv else "user-prompt-submit"
    payload = _read_stdin_json()

    # Don't fire on non-human events (task notifications, system blocks) —
    # same guard this pattern uses elsewhere; avoids noisy false injections.
    prompt = (payload.get("prompt") or "")
    if mode == "user-prompt-submit" and (
        "<task-notification>" in prompt or "[SYSTEM NOTIFICATION" in prompt
    ):
        return 0

    if mode == "session-start":
        _prune_cursors()  # this path writes none; still clear the old ones out
        findings = _recent_findings(_WINDOW_HOURS)
        if not findings:
            return 0
        window = f"in the last {_WINDOW_HOURS:g} hours"
        body = _format_findings(findings, more_label=window)
        heading = f"ZugaMind: {len(findings)} alarm(s) or wake result(s) {window}, newest last"
    else:
        session_id = str(payload.get("session_id") or "")
        cursor_file = _cursor_file(session_id)
        findings, new_offset = _new_findings(cursor_file)
        _save_cursor(cursor_file, new_offset)
        if not findings:
            return 0
        body = _format_findings(findings)
        heading = f"ZugaMind found {len(findings)} thing(s) since you last checked"

    context = (
        f"{heading} (background, unprompted):\n{body}\n"
        f"Use this if relevant to what we're working on — no need to "
        f"mention it if it isn't."
    )

    if mode == "session-start":
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": context,
            }
        }))
    else:
        sys.stdout.write(f"<system-reminder source=\"zugamind\">\n{context}\n</system-reminder>\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
