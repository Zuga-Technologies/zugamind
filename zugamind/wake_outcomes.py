"""`zugamind receipts --outcomes`: what each wake led to.

A wake is only worth something if the agent then did something. For every
successful wake in your journal this module grades the outcome, most to
least concrete:

  landed   a commit the wake made reached main/master within the window
           (default 48h) in one of the repos you name
  changed  the wake changed something else: edited a file, committed to a
           branch that has not landed, filed or updated a ticket, sent a
           message, created a task, opened an issue or PR
  noted    the only writes were notes (a tool whose name says note or
           memory, or a command or path matching --note-pattern)
  nothing  it read, thought and reported back; no write at all
  unknown  no session log found for the wake (and no repo to estimate from)

Two ways to attribute, used in this order:

1. Session logs (exact). Point --transcripts at a Claude Code projects
   folder. Each wake session is found by its first prompt ("Read the
   briefing at ...") and its time; its tool calls are read. A tool call the
   harness refused (is_error) does not count. A commit counts as the wake's
   only if a commit with the same subject (or a printed hash) exists in a
   repo you named, made during the session.
2. Time window (estimate). Without a session log, any commit made in a
   named repo between the wake and --window-hours later is credited to it.
   Other people and agents commit too, so this over-counts; the report
   labels every such wake as an estimate.

Stdlib only. Reads git through `git` subprocess calls with fixed argv (no
shell). Prints counts and commit subjects you wrote; no file or log
contents leave this module.
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

WAKE_PROMPT = "Read the briefing at"
GRADES = ("landed", "changed", "noted", "nothing", "unknown")

# Tool calls that never change anything outside the session.
_LOCAL_TOOLS = {
    "toolsearch", "read", "grep", "glob", "websearch", "webfetch", "agent", "task",
    "skill", "monitor", "listagents", "taskcreate", "taskupdate", "taskget",
    "tasklist", "taskstop", "todowrite", "schedulewakeup", "exitplanmode",
    "enterplanmode", "askuserquestion",
}
_EDIT_TOOLS = {"edit", "write", "notebookedit", "multiedit"}
_MESSAGE_TOOLS = {"pushnotification", "sendmessage", "senduserfile"}
_WRITE_VERBS = (
    "file_", "add_", "append_", "send", "create", "update", "write", "post", "put_",
    "delete", "set_", "merge", "comment", "reply", "draft", "edit", "upload", "claim",
    "close", "resolve", "mark", "link", "record", "remember", "publish", "push",
    "forward", "trash", "label", "assign", "move_", "archive", "purge", "start_print",
)
_NOTE_WORDS = ("note", "remember", "memory")
_GIT_COMMIT = re.compile(r"\bgit\b(?:\s+-[Cc]\s+\S+|\s+--?[\w-]+(?:=\S+)?)*\s+commit\b")
_OUTBOUND_CMD = re.compile(r"\bgh\s+(?:issue|pr|release)\s+(?:create|comment|edit|close|merge)\b")
_HASH_IN_OUTPUT = re.compile(r"^\[[^\]\n]*?\s([0-9a-f]{7,40})\]", re.M)
_ONELINE_HASH = re.compile(r"^([0-9a-f]{7,12}) \S", re.M)
_SCRATCH = re.compile(r"(?i)([\\/](tmp|temp|scratch)[\\/])")


# ---------------------------------------------------------------------------
# journal -> wakes
# ---------------------------------------------------------------------------

def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def wakes_from_events(events: Sequence[Tuple[datetime, str, Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Every ok, non-dry-run wake with the module whose bid won its cycle."""
    wakes = []
    last_winner: Optional[Dict[str, Any]] = None
    for t, kind, e in events:
        if kind == "cycle":
            w = e.get("winner") or {}
            if w.get("source_module"):
                last_winner = {"source": w["source_module"], "salience": w.get("salience"),
                               "cycle_ts": t}
        elif kind == "harness_invocation" and e.get("ok") and not e.get("dry_run"):
            wakes.append({
                "ts": t,
                "harness": e.get("harness"),
                "briefing": e.get("briefing"),
                "started": _parse_ts(e["started"]) if e.get("started") else None,
                "source": (last_winner or {}).get("source", "unknown"),
            })
    return wakes


# ---------------------------------------------------------------------------
# session logs
# ---------------------------------------------------------------------------

def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return ""


def read_session(path: str) -> Optional[Dict[str, Any]]:
    """A wake session's start, end, briefing name and tool calls; None if not a wake."""
    calls: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    start = end = None
    first = None
    try:
        fh = open(path, encoding="utf-8")
    except OSError:
        return None
    with fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            ts = e.get("timestamp")
            if ts:
                try:
                    t = _parse_ts(ts)
                except ValueError:
                    t = None
                if t:
                    start = start or t
                    end = t
            msg = e.get("message") or {}
            if e.get("type") == "user" and first is None:
                first = _text_of(msg.get("content")).strip()
                if not first.startswith(WAKE_PROMPT):
                    return None
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and b.get("id"):
                    if b["id"] not in calls:
                        order.append(b["id"])
                    calls[b["id"]] = {"name": b.get("name", ""), "input": b.get("input") or {},
                                      "error": None, "output": ""}
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                    c = calls[b["tool_use_id"]]
                    c["error"] = bool(b.get("is_error"))
                    c["output"] = _text_of(b.get("content"))[:4000]
    if first is None or start is None:
        return None
    m = re.search(r"zugamind_briefing_[\w-]+\.md", first)
    return {"path": path, "start": start, "end": end, "briefing": m.group(0) if m else None,
            "calls": [calls[i] for i in order]}


def find_sessions(folder: str) -> List[Dict[str, Any]]:
    """Wake sessions in a Claude Code projects folder, subagent calls folded in."""
    out = []
    for f in glob.glob(os.path.join(folder, "*.jsonl")):
        s = read_session(f)
        if not s:
            continue
        sid = os.path.splitext(os.path.basename(f))[0]
        for sub in glob.glob(os.path.join(folder, sid, "subagents", "*.jsonl")):
            sub_calls = _subagent_calls(sub)
            s["calls"].extend(sub_calls)
        out.append(s)
    out.sort(key=lambda s: s["start"])
    return out


def _subagent_calls(path: str) -> List[Dict[str, Any]]:
    calls: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    try:
        fh = open(path, encoding="utf-8")
    except OSError:
        return []
    with fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            content = (e.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and b.get("id"):
                    if b["id"] not in calls:
                        order.append(b["id"])
                    calls[b["id"]] = {"name": b.get("name", ""), "input": b.get("input") or {},
                                      "error": None, "output": ""}
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                    calls[b["tool_use_id"]]["error"] = bool(b.get("is_error"))
                    calls[b["tool_use_id"]]["output"] = _text_of(b.get("content"))[:4000]
    return [calls[i] for i in order]


def match_sessions(wakes: List[Dict[str, Any]], sessions: List[Dict[str, Any]],
                   slack_sec: int = 120) -> None:
    """Attach each wake's session in place: by briefing name, else by end time."""
    by_briefing = {s["briefing"]: s for s in sessions if s["briefing"]}
    used = set()
    for w in wakes:
        s = by_briefing.get(w.get("briefing") or "")
        if s is None:
            best = None
            for cand in sessions:
                if id(cand) in used or cand["start"] > w["ts"]:
                    continue
                gap = (w["ts"] - cand["end"]).total_seconds()
                if -5 <= gap <= slack_sec and (best is None or gap < best[0]):
                    best = (gap, cand)
            s = best[1] if best else None
        if s is not None:
            used.add(id(s))
            w["session"] = s


# ---------------------------------------------------------------------------
# classify tool calls
# ---------------------------------------------------------------------------

def _commit_subjects(cmd: str) -> List[str]:
    """First line of each -m message in a git commit command (quoted or heredoc)."""
    subs = []
    # bash heredoc: -m "$(cat <<'EOF' ... EOF)" or -F - <<'EOF' ... EOF
    heredoc = re.search(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\s*\1\b", cmd, re.S)
    if heredoc and re.search(r"(?:-m\s+\"?\$\(cat|-F\s*-|--file[= ]-)", cmd):
        subs.append(heredoc.group(2))
    # PowerShell here-string: -m @' ... '@  or  -m @" ... "@
    for m in re.finditer(r"-m\s+@(['\"])\r?\n(.*?)\r?\n\1@", cmd, re.S):
        subs.append(m.group(2))
    for m in re.finditer(r"(?:-m|--message)(?:\s+|=)(\"(?:[^\"\\]|\\.)*\"|'[^']*')", cmd):
        txt = m.group(1)[1:-1]
        if txt.startswith("$(") or txt.startswith("@"):
            continue
        subs.append(txt.replace('\\"', '"').replace("\\$", "$").replace("\\`", "`"))
    return [s.strip().splitlines()[0].strip() for s in subs if s.strip()]


def classify_calls(calls: Iterable[Dict[str, Any]],
                   note_patterns: Sequence[str] = ()) -> Dict[str, Any]:
    """Sort a session's successful tool calls into commits, changes and notes."""
    note_re = [re.compile(p) for p in note_patterns]
    out: Dict[str, Any] = {"commit_subjects": [], "commit_hashes": [], "changes": [], "notes": []}
    for c in calls:
        if c.get("error"):
            continue                      # refused by a hook or failed: did not happen
        full = c.get("name") or ""
        name = full.split("__")[-1].lower()
        inp = c.get("input") or {}
        if name in _LOCAL_TOOLS:
            continue
        if name in ("bash", "powershell"):
            cmd = str(inp.get("command", ""))
            if any(r.search(cmd) for r in note_re):
                out["notes"].append(full)
            if _GIT_COMMIT.search(cmd):
                out["commit_subjects"].extend(_commit_subjects(cmd))
                text = c.get("output") or ""
                hashes = _HASH_IN_OUTPUT.findall(text)
                if not hashes:                   # `git log --oneline -1` after a quiet commit
                    m = _ONELINE_HASH.search(text)
                    hashes = [m.group(1)] if m else []
                out["commit_hashes"].extend(hashes)
            if _OUTBOUND_CMD.search(cmd):
                out["changes"].append("gh")
            continue
        if name in _EDIT_TOOLS:
            p = str(inp.get("file_path") or inp.get("notebook_path") or "")
            if any(r.search(p) for r in note_re):
                out["notes"].append(full)
            elif not _SCRATCH.search(p):
                out["changes"].append(full)
            continue
        if name in _MESSAGE_TOOLS:
            out["changes"].append(full)
            continue
        if "__" in full and name.startswith(_WRITE_VERBS):
            if any(w in name for w in _NOTE_WORDS):
                out["notes"].append(full)
            else:
                out["changes"].append(full)
    return out


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------

def _git(repo: str, *args: str) -> Optional[str]:
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


class RepoIndex:
    """Commits in one repo over a time range, and when each reached main/master."""

    MAIN_REFS = ("refs/heads/main", "refs/heads/master",
                 "refs/remotes/origin/main", "refs/remotes/origin/master")

    def __init__(self, repo: str, since: datetime, until: datetime):
        self.repo = repo
        self.commits: List[Tuple[str, str, datetime]] = []
        out = _git(repo, "log", "--all", f"--since={since.isoformat()}",
                   f"--until={until.isoformat()}", "--format=%H%x1f%s%x1f%ct")
        for line in (out or "").splitlines():
            parts = line.split("\x1f")
            if len(parts) == 3:
                self.commits.append((parts[0], parts[1].strip(),
                                     datetime.fromtimestamp(int(parts[2]), timezone.utc)))
        self.refs = [r for r in self.MAIN_REFS if _git(repo, "rev-parse", "-q", "--verify", r)]
        self._fp: Dict[str, Dict[str, datetime]] = {}
        for r in self.refs:
            fp_out = _git(repo, "rev-list", "--first-parent", f"--since={since.isoformat()}",
                          "--format=%H %ct", r) or ""
            d = {}
            for ln in fp_out.splitlines():
                bits = ln.split()
                if len(bits) == 2 and not ln.startswith("commit "):
                    d[bits[0]] = datetime.fromtimestamp(int(bits[1]), timezone.utc)
            self._fp[r] = d

    def find(self, subjects: Sequence[str], hashes: Sequence[str],
             start: datetime, end: datetime) -> List[str]:
        """Commits made in [start, end] whose subject or hash the session printed."""
        subs = {s.strip() for s in subjects if s.strip()}
        found = []
        for h, s, t in self.commits:
            in_window = start - timedelta(minutes=5) <= t <= end + timedelta(minutes=5)
            if in_window and (s in subs or any(h.startswith(x) for x in hashes)):
                found.append(h)
        return found

    def subject(self, sha: str) -> str:
        return next((s for h, s, _t in self.commits if h == sha), "")

    def files(self, sha: str) -> List[str]:
        out = _git(self.repo, "show", "--name-only", "--format=", sha)
        return [ln.strip() for ln in (out or "").splitlines() if ln.strip()]

    def in_window(self, start: datetime, end: datetime) -> List[str]:
        return [h for h, _s, t in self.commits if start <= t <= end]

    def landed_at(self, sha: str) -> Optional[datetime]:
        """When `sha` first reached a main/master branch, or None if it has not."""
        best = None
        for r in self.refs:
            fp = self._fp.get(r, {})
            if sha in fp:
                t = fp[sha]
            else:
                out = _git(self.repo, "rev-list", "--first-parent", "--ancestry-path",
                           f"{sha}..{r}")
                if not out:
                    continue
                oldest = out.split()[-1]
                t = fp.get(oldest)
                if t is None:
                    ct = _git(self.repo, "show", "-s", "--format=%ct", oldest)
                    if not ct:
                        continue
                    t = datetime.fromtimestamp(int(ct.strip()), timezone.utc)
            if best is None or t < best:
                best = t
        return best


def discover_repos(roots: Sequence[str], max_depth: int = 4) -> List[str]:
    """Git repos at or under each root (a .git dir or file), skipping vendored trees."""
    skip = {"node_modules", ".venv", "venv", "__pycache__", "worktrees", "site-packages", "dist", "build"}
    found = []
    for root in roots:
        root = os.path.abspath(root)
        base = root.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, _files in os.walk(root):
            if os.path.exists(os.path.join(dirpath, ".git")):
                found.append(dirpath)
            if dirpath.count(os.sep) - base >= max_depth:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
    return sorted(set(found))


# ---------------------------------------------------------------------------
# grade
# ---------------------------------------------------------------------------

def grade_wakes(wakes: List[Dict[str, Any]], repos: Sequence[str], window_hours: float = 48,
                note_patterns: Sequence[str] = (), estimate: bool = True) -> List[Dict[str, Any]]:
    """Grade each wake in place (adds grade, basis, commits) and return the list.

    `estimate=False` leaves a wake without a session log as "unknown"
    instead of crediting it with every commit in the time window."""
    if not wakes:
        return wakes
    window = timedelta(hours=window_hours)
    note_re = [re.compile(p) for p in note_patterns]
    since =min(w["ts"] for w in wakes) - timedelta(hours=1)
    until = max(w["ts"] for w in wakes) + window
    index = [RepoIndex(r, since, until) for r in repos]
    for w in wakes:
        s = w.get("session")
        w["commits"] = []
        if s is not None:
            w["basis"] = "session log"
            k = classify_calls(s["calls"], note_patterns)
            landed = unlanded = note_commits = 0
            for ri in index:
                for sha in ri.find(k["commit_subjects"], k["commit_hashes"], s["start"], s["end"]):
                    files = ri.files(sha)
                    # A commit that only touches note files is a note, not a change.
                    note_only = bool(files) and bool(note_re) and all(
                        any(r.search(f) for r in note_re) for f in files)
                    t = ri.landed_at(sha)
                    ok = t is not None and t - w["ts"] <= window
                    w["commits"].append({"repo": os.path.basename(ri.repo), "sha": sha[:10],
                                         "subject": ri.subject(sha)[:120], "files": len(files),
                                         "landed": ok, "note_only": note_only})
                    if note_only:
                        note_commits += 1
                    else:
                        landed += ok
                        unlanded += not ok
            # With no repo to check against, a commit command that ran is still a change.
            unverified = not index and bool(k["commit_subjects"] or k["commit_hashes"])
            if landed:
                w["grade"] = "landed"
            elif unlanded or unverified or k["changes"]:
                w["grade"] = "changed"
            elif k["notes"] or note_commits:
                w["grade"] = "noted"
            else:
                w["grade"] = "nothing"
            w["changes"] = sorted(set(k["changes"]))
        elif index and estimate:
            w["basis"] = "time window (estimate)"
            hits = [(ri, h) for ri in index for h in ri.in_window(w["started"] or w["ts"], w["ts"] + window)]
            landed = [h for ri, h in hits if (lambda t: t is not None and t - w["ts"] <= window)(ri.landed_at(h))]
            w["commits"] = [{"repo": os.path.basename(ri.repo), "sha": h[:10], "landed": h in landed}
                            for ri, h in hits]
            w["grade"] = "landed" if landed else ("changed" if hits else "nothing")
        else:
            w["basis"] = "no session log"
            w["grade"] = "unknown"
    return wakes


def summarize_outcomes(wakes: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_source: Dict[str, Counter] = defaultdict(Counter)
    total: Counter = Counter()
    basis: Counter = Counter()
    for w in wakes:
        by_source[w["source"]][w["grade"]] += 1
        total[w["grade"]] += 1
        basis[w.get("basis", "no session log")] += 1
    graded = sum(total[g] for g in GRADES if g != "unknown")

    def rate(c: Counter, keys: Sequence[str]) -> Optional[float]:
        n = sum(c[g] for g in GRADES if g != "unknown")
        return round(sum(c[k] for k in keys) / n, 3) if n else None

    return {
        "wakes": len(wakes),
        "graded": graded,
        "basis": dict(basis),
        "grades": {g: total[g] for g in GRADES},
        "landed_rate": rate(total, ("landed",)),
        "changed_or_landed_rate": rate(total, ("landed", "changed")),
        "any_write_rate": rate(total, ("landed", "changed", "noted")),
        "by_source": {
            src: {"wakes": sum(c.values()), **{g: c[g] for g in GRADES},
                  "changed_or_landed_rate": rate(c, ("landed", "changed"))}
            for src, c in sorted(by_source.items(), key=lambda kv: -sum(kv[1].values()))
        },
    }


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def format_outcomes(s: Dict[str, Any], window_hours: float = 48) -> str:
    g = s["grades"]
    lines = [
        f"Outcomes of {s['wakes']} wakes ({s['graded']} graded; basis: "
        + ", ".join(f"{k} {v}" for k, v in s["basis"].items()) + "):",
        f"  landed on main/master within {window_hours:g}h: {g['landed']} ({_pct(s['landed_rate'])})",
        f"  changed something else (edit, branch commit, ticket, message): {g['changed']}",
        f"  wrote a note only: {g['noted']}",
        f"  no write at all: {g['nothing']}",
    ]
    if g["unknown"]:
        lines.append(f"  no session log or repo to grade from: {g['unknown']}")
    lines.append(f"  landed or changed something: {_pct(s['changed_or_landed_rate'])}; "
                 f"counting notes too: {_pct(s['any_write_rate'])}")
    lines.append("  by wake source (wakes: landed / changed / noted / nothing):")
    for src, c in s["by_source"].items():
        lines.append(f"    {src:<20} {c['wakes']:>4}: {c['landed']} / {c['changed']} / "
                     f"{c['noted']} / {c['nothing']}  ({_pct(c['changed_or_landed_rate'])} landed or changed)")
    if s["basis"].get("time window (estimate)"):
        lines.append("  Time-window grades credit every commit in the window to the wake, "
                     "so they over-count when others commit too.")
    return "\n".join(lines)


__all__ = ["wakes_from_events", "read_session", "find_sessions", "match_sessions",
           "classify_calls", "RepoIndex", "discover_repos", "grade_wakes",
           "summarize_outcomes", "format_outcomes", "GRADES"]
