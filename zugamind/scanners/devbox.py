"""Dev-box scanners: disk, local ports, dirty repos, stale heartbeats. Opt-in.

Nothing here runs until you write a config file (`zugamind devbox --init`
writes a starter one). The file is `devbox.json` in the data dir, or the
path in ZUGAMIND_DEVBOX_CONFIG:

    {
      "disk":       [{"path": "/", "min_free_gb": 10, "min_free_pct": 5}],
      "ports":      [{"name": "api", "port": 8000, "host": "127.0.0.1", "down_after": 2}],
      "repos":      ["~/code/app", "~/code/lib"],
      "dirty_after_hours": 24,
      "heartbeats": [{"name": "backup", "path": "~/backups/last-ok", "max_age_hours": 26}]
    }

Every section is optional. Each check is one `scan_*` function:

  scan_devbox_disk        free space under min_free_gb or min_free_pct.
                          Under half of min_free_gb is critical.
  scan_devbox_ports       a TCP connect to host:port failed `down_after`
                          checks in a row (default 2, so one blip is not an
                          outage). A new outage gets a new id; a long one is
                          reported once, then habituated.
  scan_devbox_dirty       a repo has had uncommitted changes for
                          dirty_after_hours. Weaker when only generated
                          files (lockfiles, renders, build output) are dirty
                          or nothing moved since the last report.
  scan_devbox_heartbeats  a file some job touches when it succeeds is older
                          than max_age_hours, or missing.

Privacy and injection: a trigger carries METADATA only (paths, counts,
sizes, ages). No file contents, file names inside a repo, diffs or log lines
reach the briefing, so nothing a repo contains can instruct the agent.

Stdlib only; Windows, macOS and Linux. Fail-silent per the scanner
contract: a bad config or a failed check returns [], never raises.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("zugamind.scanners.devbox")

_MAX_TRIGGERS = 5
_GB = 1024 ** 3

# Paths a tool writes and a person does not: a dirty set made only of these
# is churn, not carried work (same rules as the custom-scanner example).
_GENERATED_SUFFIXES = (
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json",
    "poetry.lock", "Pipfile.lock", "uv.lock", "Cargo.lock", "composer.lock",
    "Gemfile.lock", "go.sum", "flake.lock",
)
_GENERATED_DIR_PARTS = ("node_modules/", "__pycache__/", "dist/", "build/", ".venv/")
_GENERATED_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tga", ".tif", ".tiff",
    ".exr", ".hdr", ".psd", ".ico", ".mp4", ".mov", ".webm", ".avi", ".mkv",
    ".wav", ".mp3", ".ogg", ".flac", ".blend", ".blend1", ".fbx", ".glb", ".gltf",
    ".usd", ".usdz", ".abc", ".pyc", ".log",
)
# Scored by WorldSignalsModule as 0.25 + 0.4*relevance + 0.2*urgency:
# strong -> 0.61 (can buy a wake at a typical floor), weak -> 0.43 (stream only).
_STRONG = {"novelty": 0.5, "relevance": 0.7, "urgency": 0.4}
_WEAK = {"novelty": 0.3, "relevance": 0.35, "urgency": 0.2}


# ---------------------------------------------------------------------------
# config and state
# ---------------------------------------------------------------------------

def _data_dir() -> Path:
    from foundation import config as _config  # lazy: scanners stay importable standalone
    return Path(_config.DATA_DIR)


def config_path() -> Path:
    env = os.environ.get("ZUGAMIND_DEVBOX_CONFIG", "").strip()
    return Path(env).expanduser() if env else _data_dir() / "devbox.json"


def load_config() -> Optional[Dict[str, Any]]:
    """The parsed config, or None when there is none (the pack is off) or it is unreadable."""
    p = config_path()
    try:
        if not p.exists():
            return None
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        logger.warning("devbox config %s unreadable, dev-box checks off: %s", p, e)
        return None
    return cfg if isinstance(cfg, dict) else None


def _state_file() -> Path:
    return _data_dir() / "scanner_cache" / "devbox_state.json"


def _load_state() -> Dict[str, Any]:
    try:
        raw = json.loads(_state_file().read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(section: str, value: Dict[str, Any]) -> None:
    from foundation.fs import atomic_write_text
    try:
        state = _load_state()
        state[section] = value
        _state_file().parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(_state_file(), json.dumps(state, sort_keys=True))
    except Exception as e:  # noqa: BLE001 — state is best-effort
        logger.debug("devbox state save failed (non-fatal): %s", e)


def _num(d: Dict[str, Any], key: str, default: float) -> float:
    try:
        v = float(d.get(key, default))
        return v if v >= 0 else default
    except (TypeError, ValueError):
        return default


def _entries(cfg: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    v = cfg.get(key) or []
    return [e for e in v if isinstance(e, dict)] if isinstance(v, list) else []


def _expand(p: str) -> str:
    return os.path.expandvars(os.path.expanduser(str(p)))


# ---------------------------------------------------------------------------
# disk
# ---------------------------------------------------------------------------

def measure_disk(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    path = _expand(entry.get("path") or os.path.expanduser("~"))
    try:
        du = shutil.disk_usage(path)
    except OSError:
        return None
    free_gb = du.free / _GB
    pct = 100.0 * du.free / du.total if du.total else 0.0
    min_gb = _num(entry, "min_free_gb", 10)
    min_pct = _num(entry, "min_free_pct", 5)
    level = "ok"
    if free_gb < min_gb / 2:
        level = "critical"
    elif free_gb < min_gb or pct < min_pct:
        level = "low"
    return {"path": path, "free_gb": round(free_gb, 1), "free_pct": round(pct, 1),
            "total_gb": round(du.total / _GB, 1), "level": level}


def scan_devbox_disk() -> List[Dict[str, Any]]:
    try:
        cfg = load_config()
        if not cfg:
            return []
        out = []
        for entry in _entries(cfg, "disk"):
            m = measure_disk(entry)
            if not m or m["level"] == "ok":
                continue
            critical = m["level"] == "critical"
            out.append({
                "type": "local_systemic_failure" if critical else "system_health",
                "id": f"devbox:disk:{m['path']}:{m['level']}",
                "detail": f"Disk {m['path']} {m['level']}: {m['free_gb']} GB free "
                          f"({m['free_pct']}% of {m['total_gb']} GB)",
                "service": f"disk {m['path']}",
                "novelty": 0.6, "relevance": 0.8, "urgency": 0.9 if critical else 0.5,
                "bypass_habituation": critical,
                **{k: m[k] for k in ("path", "free_gb", "free_pct", "total_gb")},
            })
        return out[:_MAX_TRIGGERS]
    except Exception as e:  # noqa: BLE001
        logger.debug("devbox disk scan failed: %s", e)
        return []


# ---------------------------------------------------------------------------
# ports
# ---------------------------------------------------------------------------

def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def scan_devbox_ports() -> List[Dict[str, Any]]:
    try:
        cfg = load_config()
        if not cfg:
            return []
        entries = _entries(cfg, "ports")
        if not entries:
            return []
        prev = _load_state().get("ports", {})
        now = time.time()
        state: Dict[str, Any] = {}
        out = []
        for e in entries:
            try:
                port = int(e.get("port"))
            except (TypeError, ValueError):
                continue
            host = str(e.get("host") or "127.0.0.1")
            name = str(e.get("name") or f"{host}:{port}")
            key = f"{host}:{port}"
            down_after = max(1, int(_num(e, "down_after", 2)))
            if port_open(host, port):
                continue                      # up: forget any failure streak
            p = prev.get(key) or {}
            fails = int(p.get("fails", 0)) + 1
            since = float(p.get("since", now))
            state[key] = {"fails": fails, "since": since}
            if fails < down_after:
                continue
            mins = (now - since) / 60
            out.append({
                "type": "local_service_down",
                "id": f"devbox:port:{key}:{int(since)}",
                "detail": f"{name} is down: nothing answers on {key} "
                          f"({fails} checks in a row, {mins:.0f} min)",
                "service": name, "host": host, "port": port, "failed_checks": fails,
                "novelty": 0.7, "relevance": 0.8, "urgency": 0.7,
            })
        _save_state("ports", state)
        return out[:_MAX_TRIGGERS]
    except Exception as e:  # noqa: BLE001
        logger.debug("devbox port scan failed: %s", e)
        return []


# ---------------------------------------------------------------------------
# dirty repos
# ---------------------------------------------------------------------------

def _is_generated(path: str) -> bool:
    norm = path.replace("\\", "/")
    if norm.endswith(_GENERATED_SUFFIXES) or norm.lower().endswith(_GENERATED_EXTENSIONS):
        return True
    return any(part in norm for part in _GENERATED_DIR_PARTS)


_SURVEY_ERROR = object()


def survey_repo(repo: str) -> Any:
    """None if clean, _SURVEY_ERROR if git could not answer, else counts."""
    try:
        r = subprocess.run(["git", "-C", repo, "status", "--porcelain", "-z", "-uall"],
                           capture_output=True, text=True, timeout=10, errors="replace")
        if r.returncode != 0:
            return _SURVEY_ERROR
        tokens = r.stdout.split("\0")
        paths = []
        i = 0
        while i < len(tokens):
            rec = tokens[i]
            i += 1
            if not rec:
                continue
            paths.append(rec[3:])
            if "R" in rec[:2] or "C" in rec[:2]:
                i += 1                         # a rename/copy carries its old path next
        if not paths:
            return None
        stat = subprocess.run(["git", "-C", repo, "diff", "--shortstat", "HEAD"],
                              capture_output=True, text=True, timeout=10,
                              errors="replace").stdout.strip()
        return {
            "files": len(paths),
            "authored_files": sum(1 for p in paths if not _is_generated(p)),
            "churn": stat,
            "fingerprint": hashlib.sha1(("|".join(sorted(paths)) + "||" + stat)
                                        .encode("utf-8", "replace")).hexdigest()[:16],
        }
    except Exception as e:  # noqa: BLE001
        logger.debug("git survey failed for %s: %s", repo, e)
        return _SURVEY_ERROR


def scan_devbox_dirty() -> List[Dict[str, Any]]:
    try:
        cfg = load_config()
        if not cfg:
            return []
        repos = [_expand(r) for r in (cfg.get("repos") or []) if isinstance(r, str) and r.strip()]
        if not repos:
            return []
        threshold = _num(cfg, "dirty_after_hours", 24) * 3600
        now = time.time()
        prev = _load_state().get("dirty", {})
        state = {r: v for r, v in prev.items() if r in repos and isinstance(v, dict)}
        cands = []
        for repo in repos:
            s = survey_repo(repo)
            if s is _SURVEY_ERROR:
                continue                       # unknown is not clean: keep its clock
            if s is None:
                state.pop(repo, None)
                continue
            entry = state.get(repo)
            if entry is None:
                state[repo] = {"first_seen": now}
                continue
            first = _num(entry, "first_seen", now)
            age = now - first
            if age < threshold:
                continue
            # Reported already: say it again only after another full threshold.
            if now - _num(entry, "reported_at", 0) < threshold:
                continue
            authored = s["authored_files"] > 0
            moved = s["fingerprint"] != entry.get("fingerprint")
            detail = f"{repo} has had uncommitted changes for {age / 3600:.1f}h " \
                     f"({s['files']} files, {s['authored_files']} hand-written)"
            if not authored:
                detail += ", generated files only"
            elif not moved:
                detail += ", unchanged since last report"
            cands.append(({
                "type": "dirty_worktree",
                "id": f"devbox:dirty:{repo}:{s['fingerprint']}",
                "detail": detail[:280],
                **(_STRONG if authored and moved else _WEAK),
                "repo": repo, "dirty_hours": round(age / 3600, 1), "dirty_files": s["files"],
                "authored_files": s["authored_files"], "churn": s["churn"],
            }, s["fingerprint"], first))
        cands.sort(key=lambda c: (-c[0]["relevance"], -c[0]["dirty_hours"]))
        out = []
        for trig, fp, first in cands[:_MAX_TRIGGERS]:
            out.append(trig)
            state[trig["repo"]] = {"first_seen": first, "fingerprint": fp, "reported_at": now}
        _save_state("dirty", state)
        return out
    except Exception as e:  # noqa: BLE001
        logger.debug("devbox dirty scan failed: %s", e)
        return []


# ---------------------------------------------------------------------------
# heartbeats
# ---------------------------------------------------------------------------

def measure_heartbeat(entry: Dict[str, Any], now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    if not entry.get("path"):
        return None
    now = time.time() if now is None else now
    path = _expand(entry["path"])
    limit = _num(entry, "max_age_hours", 25)
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return {"path": path, "name": entry.get("name") or path, "age_hours": None,
                "limit_hours": limit, "stale": True, "mtime": None}
    age = (now - mtime) / 3600
    return {"path": path, "name": entry.get("name") or path, "age_hours": round(age, 1),
            "limit_hours": limit, "stale": age > limit, "mtime": int(mtime)}


def scan_devbox_heartbeats() -> List[Dict[str, Any]]:
    try:
        cfg = load_config()
        if not cfg:
            return []
        out = []
        for e in _entries(cfg, "heartbeats"):
            m = measure_heartbeat(e)
            if not m or not m["stale"]:
                continue
            if m["age_hours"] is None:
                detail = f"heartbeat '{m['name']}' is missing: {m['path']}"
            else:
                detail = (f"heartbeat '{m['name']}' is {m['age_hours']}h old "
                          f"(limit {m['limit_hours']:g}h): {m['path']}")
            out.append({
                "type": "local_service_down",
                # A new stale period (the file was touched, then went stale
                # again) is a new id; one long silence is reported once.
                "id": f"devbox:heartbeat:{m['path']}:{m['mtime']}",
                "detail": detail[:280], "service": str(m["name"]),
                "path": m["path"], "age_hours": m["age_hours"], "limit_hours": m["limit_hours"],
                "novelty": 0.6, "relevance": 0.8, "urgency": 0.7,
            })
        return out[:_MAX_TRIGGERS]
    except Exception as e:  # noqa: BLE001
        logger.debug("devbox heartbeat scan failed: %s", e)
        return []


# ---------------------------------------------------------------------------
# one-shot report and starter config (for `zugamind devbox`)
# ---------------------------------------------------------------------------

def report(cfg: Dict[str, Any]) -> List[str]:
    """One line per configured check, measured now. Reads nothing but metadata."""
    lines = []
    for e in _entries(cfg, "disk"):
        m = measure_disk(e)
        lines.append(f"disk  {e.get('path')}: unreadable" if not m else
                     f"disk  {m['path']}: {m['free_gb']} GB free ({m['free_pct']}%) -> {m['level']}")
    for e in _entries(cfg, "ports"):
        host, port = str(e.get("host") or "127.0.0.1"), e.get("port")
        try:
            up = port_open(host, int(port))
        except (TypeError, ValueError):
            lines.append(f"port  {e.get('name') or port}: bad port {port!r}")
            continue
        lines.append(f"port  {e.get('name') or port} ({host}:{port}): {'up' if up else 'DOWN'}")
    for r in cfg.get("repos") or []:
        s = survey_repo(_expand(r))
        lines.append(f"repo  {r}: " + ("not a git repo or git failed" if s is _SURVEY_ERROR else
                                       "clean" if s is None else
                                       f"{s['files']} uncommitted files ({s['authored_files']} hand-written)"))
    for e in _entries(cfg, "heartbeats"):
        m = measure_heartbeat(e)
        if not m:
            lines.append("heart (entry has no path)")
            continue
        state = "missing" if m["age_hours"] is None else f"{m['age_hours']}h old"
        lines.append(f"heart {m['name']}: {state}, limit {m['limit_hours']:g}h -> "
                     f"{'STALE' if m['stale'] else 'ok'}")
    return lines


def starter_config(cwd: Optional[str] = None) -> Dict[str, Any]:
    """Disk check on the home drive; the current repo if cwd is in one."""
    cfg: Dict[str, Any] = {
        "disk": [{"path": os.path.expanduser("~"), "min_free_gb": 10, "min_free_pct": 5}],
        "ports": [],
        "repos": [],
        "dirty_after_hours": 24,
        "heartbeats": [],
    }
    cwd = cwd or os.getcwd()
    try:
        top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=10)
        if top.returncode == 0 and top.stdout.strip():
            cfg["repos"].append(str(Path(top.stdout.strip())))
    except (OSError, subprocess.SubprocessError):
        pass
    return cfg


SCANNERS = {
    "scan_devbox_disk": scan_devbox_disk,
    "scan_devbox_ports": scan_devbox_ports,
    "scan_devbox_dirty": scan_devbox_dirty,
    "scan_devbox_heartbeats": scan_devbox_heartbeats,
}

__all__ = list(SCANNERS) + ["load_config", "config_path", "report", "starter_config",
                            "measure_disk", "measure_heartbeat", "port_open", "survey_repo"]
