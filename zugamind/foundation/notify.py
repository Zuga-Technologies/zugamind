"""Tell a person when ZugaMind wakes their agent or raises an alarm. Opt-in.

Two channels, both plain HTTPS POSTs through urllib (stdlib only):

  ntfy     a push to your phone through ntfy (https://ntfy.sh or your own
           server). Set a topic; install the ntfy app and subscribe to it.
  webhook  a JSON POST to any URL (Slack/Discord incoming webhooks, n8n,
           your own endpoint): {"event", "title", "message", "ts"}.

Configuration comes from two places ONLY, environment first:

  ZUGAMIND_NTFY_TOPIC, ZUGAMIND_NTFY_SERVER (default https://ntfy.sh),
  ZUGAMIND_NOTIFY_WEBHOOK, ZUGAMIND_NOTIFY_ON (default "wake,alarm")

or `notify.json` in the data dir:

  {"ntfy": {"topic": "...", "server": "https://ntfy.sh"},
   "webhook": {"url": "https://..."},
   "on": ["wake", "alarm"]}

Never a repo .env: a topic or webhook URL is a bearer secret (anyone who
knows it can read or post to it), so it lives in your environment or your
private data dir, not in a file that can be committed. For the same reason
the topic and URL are never logged or journaled; a failed send records the
channel name and the HTTP status only.

Safety: https only (http allowed for localhost), no redirects followed (a
30x would carry the payload and the secret to another host), a 5-second
timeout, and at most MAX_PER_HOUR sends per process so a flapping alarm
cannot flood a phone. Sending never raises into the cycle.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlsplit

logger = logging.getLogger("zugamind.notify")

MAX_PER_HOUR = 12
TIMEOUT_SEC = 5.0
_EVENTS = ("wake", "alarm")
_sent: List[float] = []


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None                       # surface the 30x as an HTTPError, follow nothing


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect)


def _data_dir() -> Path:
    from foundation import config as _config
    return Path(_config.DATA_DIR)


def _allowed_url(url: str) -> bool:
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    if u.scheme == "https" and u.hostname:
        return True
    return u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")


def load_settings() -> Dict[str, Any]:
    """{'ntfy': (server, topic) | None, 'webhook': url | None, 'on': set}. Never logged."""
    file_cfg: Dict[str, Any] = {}
    try:
        p = _data_dir() / "notify.json"
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            file_cfg = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        logger.warning("notify.json unreadable; using the environment only")
    ntfy_cfg = file_cfg.get("ntfy") if isinstance(file_cfg.get("ntfy"), dict) else {}
    hook_cfg = file_cfg.get("webhook") if isinstance(file_cfg.get("webhook"), dict) else {}

    topic = (os.environ.get("ZUGAMIND_NTFY_TOPIC") or str(ntfy_cfg.get("topic") or "")).strip()
    server = (os.environ.get("ZUGAMIND_NTFY_SERVER") or str(ntfy_cfg.get("server") or "")
              or "https://ntfy.sh").strip().rstrip("/")
    hook = (os.environ.get("ZUGAMIND_NOTIFY_WEBHOOK") or str(hook_cfg.get("url") or "")).strip()
    on_env = os.environ.get("ZUGAMIND_NOTIFY_ON")
    if on_env is not None and on_env.strip():
        on = {x.strip() for x in on_env.split(",") if x.strip()}
    elif isinstance(file_cfg.get("on"), list):
        on = {str(x) for x in file_cfg["on"]}
    else:
        on = set(_EVENTS)
    return {
        "ntfy": (server, topic) if topic and _allowed_url(server) else None,
        "webhook": hook if hook and _allowed_url(hook) else None,
        "on": on & set(_EVENTS),
        "rejected": [name for name, val, ok in (("ntfy", topic, _allowed_url(server)),
                                                ("webhook", hook, _allowed_url(hook)))
                     if val and not ok],
    }


def configured() -> List[str]:
    """Channel names that are set up (names only; for doctor/status)."""
    s = load_settings()
    return [c for c in ("ntfy", "webhook") if s[c]]


def _post(url: str, data: bytes, headers: Dict[str, str]) -> int:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with _opener().open(req, timeout=TIMEOUT_SEC) as resp:
        return int(resp.status)


def _rate_ok(now: float) -> bool:
    while _sent and now - _sent[0] > 3600:
        _sent.pop(0)
    return len(_sent) < MAX_PER_HOUR


def notify(event: str, title: str, message: str) -> Dict[str, Any]:
    """Send one notification on every configured channel. Never raises.

    Returns {"sent": [...channels...], "failed": {channel: reason}, "skipped": reason?}.
    Reasons carry a status code or an exception class name, never the URL."""
    out: Dict[str, Any] = {"sent": [], "failed": {}}
    try:
        s = load_settings()
        channels = [c for c in ("ntfy", "webhook") if s[c]]
        if not channels:
            out["skipped"] = "not_configured"
            return out
        if event not in s["on"]:
            out["skipped"] = f"event_off:{event}"
            return out
        now = time.time()
        if not _rate_ok(now):
            out["skipped"] = "rate_limited"
            return out
        _sent.append(now)
        title, message = title[:200], message[:1500]
        if s["ntfy"]:
            server, topic = s["ntfy"]
            try:
                code = _post(f"{server}/{quote(topic, safe='')}", message.encode("utf-8"),
                             {"Title": title.encode("ascii", "replace").decode("ascii"),
                              "Priority": "high" if event == "alarm" else "default",
                              "Tags": "rotating_light" if event == "alarm" else "robot"})
                (out["sent"].append("ntfy") if 200 <= code < 300
                 else out["failed"].__setitem__("ntfy", f"http_{code}"))
            except urllib.error.HTTPError as e:
                out["failed"]["ntfy"] = f"http_{e.code}"
            except Exception as e:  # noqa: BLE001
                out["failed"]["ntfy"] = type(e).__name__
        if s["webhook"]:
            body = json.dumps({"event": event, "title": title, "message": message,
                               "ts": datetime.now(timezone.utc).isoformat()}).encode("utf-8")
            try:
                code = _post(s["webhook"], body, {"Content-Type": "application/json"})
                (out["sent"].append("webhook") if 200 <= code < 300
                 else out["failed"].__setitem__("webhook", f"http_{code}"))
            except urllib.error.HTTPError as e:
                out["failed"]["webhook"] = f"http_{e.code}"
            except Exception as e:  # noqa: BLE001
                out["failed"]["webhook"] = type(e).__name__
    except Exception as e:  # noqa: BLE001 — a notification must never break a cycle
        out["failed"]["notify"] = type(e).__name__
    if out["failed"]:
        logger.warning("notify %s failed on %s", event,
                       ", ".join(f"{k} ({v})" for k, v in out["failed"].items()))
    return out


def wake_message(winner: Dict[str, Any], results: List[Dict[str, Any]]) -> Optional[tuple]:
    """(title, body) for a real wake, or None for a dry run."""
    real = [r for r in results if not r.get("dry_run")]
    if not real:
        return None
    names = ", ".join(str(r.get("harness") or "?") for r in real)
    ok = all(r.get("ok") for r in real)
    title = f"ZugaMind woke {names}" + ("" if ok else " (failed)")
    lines = [f"Why: {winner.get('source_module', '?')}: {str(winner.get('content', ''))[:300]}"]
    for r in real:
        first = next((ln.strip() for ln in str(r.get("stdout") or "").splitlines() if ln.strip()), "")
        if first:
            lines.append(f"{r.get('harness')}: {first[:400]}")
        elif not r.get("ok"):
            lines.append(f"{r.get('harness')}: {r.get('error') or 'exit ' + str(r.get('returncode'))}")
    return title, "\n".join(lines)


__all__ = ["notify", "load_settings", "configured", "wake_message", "MAX_PER_HOUR"]
