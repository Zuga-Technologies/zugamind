"""foundation/notify.py: phone (ntfy) and webhook alerts (0.9.2).

All against a local fake HTTP server: nothing leaves this machine. Checked:
off unless configured, ntfy and webhook payloads, env beats notify.json,
a repo .env is never read, https only, redirects are not followed, errors
and timeouts never raise, the secret never reaches a log or the journal,
the hourly cap, the event filter, and the runner sends on a real wake and
alarm but never on a dry run.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import act.command_actuator as command_actuator
import continuity.journal as journal
import foundation.config as config
import stream.runner as runner_mod
from foundation import notify
from stream.runner import StreamRunner

SECRET_TOPIC = "zm-test-topic-s3cr3t-4f9a"


class _Server:
    """Records every request; `mode` decides the reply."""

    def __init__(self, mode="ok", redirect_to=None, delay=0.0):
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                outer.requests.append({"path": self.path, "headers": dict(self.headers),
                                       "body": self.rfile.read(n).decode("utf-8")})
                if delay:
                    time.sleep(delay)
                if mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", redirect_to)
                    self.end_headers()
                    return
                self.send_response(500 if mode == "error" else 200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def server():
    servers = []

    def make(**kw):
        s = _Server(**kw)
        servers.append(s)
        return s
    yield make
    for s in servers:
        s.close()


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(notify, "_sent", [])


# --- off by default ---------------------------------------------------------------------

def test_not_configured_sends_nothing():
    assert notify.notify("wake", "t", "m") == {"sent": [], "failed": {}, "skipped": "not_configured"}
    assert notify.configured() == []


def test_a_repo_dotenv_is_never_read(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(f"ZUGAMIND_NTFY_TOPIC={SECRET_TOPIC}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert notify.configured() == []


# --- payloads -------------------------------------------------------------------------

def test_ntfy_push_and_webhook_json(server, monkeypatch):
    s = server()
    monkeypatch.setenv("ZUGAMIND_NTFY_SERVER", s.url)
    monkeypatch.setenv("ZUGAMIND_NTFY_TOPIC", SECRET_TOPIC)
    monkeypatch.setenv("ZUGAMIND_NOTIFY_WEBHOOK", s.url + "/hook")
    res = notify.notify("alarm", "ZugaMind alarm", "disk is full")
    assert res == {"sent": ["ntfy", "webhook"], "failed": {}}
    push, hook = s.requests
    assert push["path"] == "/" + SECRET_TOPIC and push["body"] == "disk is full"
    assert push["headers"]["Title"] == "ZugaMind alarm" and push["headers"]["Priority"] == "high"
    body = json.loads(hook["body"])
    assert hook["path"] == "/hook" and body["event"] == "alarm" and body["message"] == "disk is full"


def test_notify_json_is_used_and_env_wins(server, monkeypatch):
    s1, s2 = server(), server()
    (config.DATA_DIR).mkdir(parents=True, exist_ok=True)
    (config.DATA_DIR / "notify.json").write_text(json.dumps(
        {"webhook": {"url": s1.url}, "on": ["wake"]}), encoding="utf-8")
    assert notify.notify("wake", "t", "m")["sent"] == ["webhook"] and len(s1.requests) == 1
    assert notify.notify("alarm", "t", "m")["skipped"] == "event_off:alarm"
    monkeypatch.setenv("ZUGAMIND_NOTIFY_WEBHOOK", s2.url)
    monkeypatch.setenv("ZUGAMIND_NOTIFY_ON", "alarm")
    assert notify.notify("alarm", "t", "m")["sent"] == ["webhook"]
    assert len(s1.requests) == 1 and len(s2.requests) == 1


# --- safety -----------------------------------------------------------------------------

def test_plain_http_to_a_remote_host_is_refused(monkeypatch):
    monkeypatch.setenv("ZUGAMIND_NOTIFY_WEBHOOK", "http://example.com/hook")
    monkeypatch.setenv("ZUGAMIND_NTFY_TOPIC", SECRET_TOPIC)
    monkeypatch.setenv("ZUGAMIND_NTFY_SERVER", "ftp://example.com")
    s = notify.load_settings()
    assert s["webhook"] is None and s["ntfy"] is None
    assert sorted(s["rejected"]) == ["ntfy", "webhook"]
    assert notify.notify("wake", "t", "m")["skipped"] == "not_configured"


def test_a_redirect_is_not_followed(server, monkeypatch):
    elsewhere = server()
    s = server(mode="redirect", redirect_to=elsewhere.url + "/stolen")
    monkeypatch.setenv("ZUGAMIND_NOTIFY_WEBHOOK", s.url)
    res = notify.notify("wake", "t", "m")
    assert res["failed"] == {"webhook": "http_302"}
    assert elsewhere.requests == []                        # the payload went nowhere else


def test_errors_and_timeouts_never_raise_or_leak_the_secret(server, monkeypatch, caplog):
    bad = server(mode="error")
    slow = server(delay=2.0)
    monkeypatch.setattr(notify, "TIMEOUT_SEC", 0.5)
    monkeypatch.setenv("ZUGAMIND_NTFY_SERVER", bad.url)
    monkeypatch.setenv("ZUGAMIND_NTFY_TOPIC", SECRET_TOPIC)
    monkeypatch.setenv("ZUGAMIND_NOTIFY_WEBHOOK", slow.url + "/" + SECRET_TOPIC)
    t0 = time.time()
    with caplog.at_level(logging.DEBUG, logger="zugamind.notify"):
        res = notify.notify("wake", "t", "m")
    assert time.time() - t0 < 2.0
    assert res["failed"]["ntfy"] == "http_500"
    assert res["failed"]["webhook"] in ("TimeoutError", "timeout", "URLError", "socket.timeout")
    assert SECRET_TOPIC not in caplog.text and bad.url not in caplog.text
    assert SECRET_TOPIC not in json.dumps(res)


def test_hourly_cap(server, monkeypatch):
    s = server()
    monkeypatch.setattr(notify, "MAX_PER_HOUR", 2)
    monkeypatch.setenv("ZUGAMIND_NOTIFY_WEBHOOK", s.url)
    assert [notify.notify("alarm", "t", str(i)).get("skipped") for i in range(3)] == \
        [None, None, "rate_limited"]
    assert len(s.requests) == 2


def test_wake_message_is_none_for_a_dry_run_and_short_otherwise():
    w = {"source_module": "infrastructure", "content": "api is down"}
    assert notify.wake_message(w, [{"harness": "h", "ok": True, "dry_run": True}]) is None
    title, body = notify.wake_message(w, [{"harness": "claude-code", "ok": True, "dry_run": False,
                                           "stdout": "\nDONE: restarted the api\nmore lines"}])
    assert title == "ZugaMind woke claude-code"
    assert body == "Why: infrastructure: api is down\nclaude-code: DONE: restarted the api"


# --- runner -----------------------------------------------------------------------------

def _crit():
    return [{"type": "local_service_down", "service": "api", "id": "x",
             "detail": "api is down", "urgency": 0.95, "relevance": 0.9}]


def _wire(server, monkeypatch):
    s = server()
    monkeypatch.setenv("ZUGAMIND_NOTIFY_WEBHOOK", s.url + "/" + SECRET_TOPIC)
    monkeypatch.setattr(command_actuator, "load_quiet_hours", lambda *a, **kw: None)
    monkeypatch.setattr(command_actuator, "load_harness_configs", lambda *a, **kw: [
        {"name": "h", "command": ["h"], "enabled": True, "max_per_hour": 99, "max_per_day": 99,
         "wake_min_salience": 0.0}])
    monkeypatch.setattr(runner_mod, "escalate_for_action", lambda intent, dry_run=False: {"ok": True})
    monkeypatch.setattr(journal, "build_briefing", lambda *a, **kw: "briefing")
    monkeypatch.setattr(command_actuator, "invoke_harness", lambda hc, b, dry_run=False: {
        "harness": "h", "ok": True, "dry_run": dry_run, "stdout": "DONE: fixed it"})
    return s


def test_runner_never_notifies_on_a_dry_run(server, monkeypatch):
    s = _wire(server, monkeypatch)
    r = StreamRunner(extra_scanners={"scan_crit": _crit}, include_default_scanners=False, dry_run=True)
    r.run_once()
    assert [e["kind"] for e in journal.read_events(limit=None) if e["kind"] == "alarm"] == ["alarm"]
    assert s.requests == []


def test_runner_notifies_on_a_real_wake_and_alarm(server, monkeypatch):
    s = _wire(server, monkeypatch)
    StreamRunner(extra_scanners={"scan_crit": _crit}, include_default_scanners=False,
                 dry_run=False).run_once()
    events = sorted(json.loads(r["body"])["event"] for r in s.requests)
    assert events == ["alarm", "wake"]
    wake = next(json.loads(r["body"]) for r in s.requests if json.loads(r["body"])["event"] == "wake")
    assert "DONE: fixed it" in wake["message"]
    notes = [e for e in journal.read_events(limit=None) if e.get("kind") == "person_notified"]
    assert {e["event"] for e in notes} == {"alarm", "wake"}
    assert all(e["sent"] == ["webhook"] for e in notes)
    assert SECRET_TOPIC not in journal.JOURNAL_FILE.read_text(encoding="utf-8")
