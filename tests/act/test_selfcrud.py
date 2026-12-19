"""Tests for act/selfcrud.py — engine-drafted scanners, human-promoted.

The adversarial set lives in selfcrud_adversarial.json next to this file and was
committed before the validator existed.
"""
from __future__ import annotations

import json
import random
import socket
from pathlib import Path

import pytest

import act.selfcrud as selfcrud
import foundation.config as config

REPO = Path(__file__).resolve().parents[2]
ADVERSARIAL = json.loads((Path(__file__).with_name("selfcrud_adversarial.json")).read_text(encoding="utf-8"))
TOKEN = "t0ken-for-tests-" + "x" * 16


def good(name: str, extra: str = "") -> str:
    return (
        '"""A well-behaved draft."""\n'
        "import json\n"
        "import datetime\n"
        "from dataclasses import dataclass\n"
        "from scanners import safe_http\n\n"
        "LIMIT = 3\n\n\n"
        "@dataclass\n"
        "class Item:\n"
        "    title: str\n"
        "    score: float = 0.0\n\n\n"
        f"def {name}():\n"
        "    status, data = safe_http.fetch_json('https://example.invalid/f.json', state={})\n"
        "    when = datetime.datetime.strptime('2026-01-02', '%Y-%m-%d')\n"
        "    it = Item('hello', 0.4)\n"
        "    return [{'type': 'probe', 'detail': it.title + ' ' + status + ' ' + str(when.year),\n"
        "             'id': 'p1', 'novelty': safe_http.clamp01(it.score)}]\n"
        f"{extra}"
    )


@pytest.fixture
def data_dir():
    return Path(config._dir_from_env("ZUGAMIND_DATA_DIR", config.DATA_DIR))


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(selfcrud.ENABLE_ENV, "1")
    monkeypatch.setenv(selfcrud.TOKEN_ENV, TOKEN)
    selfcrud._PASSED.clear()
    yield
    selfcrud._PASSED.clear()


def _ready(name: str) -> None:
    assert selfcrud.draft(name, good(name))["ok"]
    r = selfcrud.dry_run(name)
    assert r["ok"], r


# --- the surface is off by default -----------------------------------------

def test_off_by_default_writes_nothing(monkeypatch, data_dir):
    monkeypatch.delenv(selfcrud.ENABLE_ENV, raising=False)
    monkeypatch.setenv(selfcrud.TOKEN_ENV, TOKEN)
    for r in (selfcrud.draft("scan_x", good("scan_x")), selfcrud.dry_run("scan_x"),
              selfcrud.promote("scan_x", TOKEN)):
        assert r["ok"] is False and r["stage"] == "disabled"
    assert not data_dir.exists() or not any(data_dir.rglob("*"))


@pytest.mark.parametrize("value", ["0", "true", "yes", " 1", "1 ", ""])
def test_only_exact_1_enables(monkeypatch, value):
    monkeypatch.setenv(selfcrud.ENABLE_ENV, value)
    assert selfcrud.draft("scan_x", good("scan_x"))["stage"] == "disabled"


# --- happy path --------------------------------------------------------------

def test_happy_path_promotes_into_data_dir_only(on, data_dir):
    _ready("scan_good_one")
    r = selfcrud.promote("scan_good_one", TOKEN)
    assert r["ok"] and r["stage"] == "promoted"
    dest = data_dir / "scanners_promoted" / "scan_good_one.py"
    assert dest.read_text(encoding="utf-8") == good("scan_good_one")
    manifest = json.loads((dest.parent / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["scan_good_one"]["sha256"] == r["sha256"]
    pkg = Path(selfcrud.__file__).resolve().parent.parent
    assert not list(pkg.rglob("scan_good_one*"))


def test_every_file_written_goes_through_atomic_writer(on, data_dir, monkeypatch):
    written = []
    real = selfcrud.atomic_write_text

    def spy(path, text):
        written.append(Path(path).resolve())
        return real(path, text)

    monkeypatch.setattr(selfcrud, "atomic_write_text", spy)
    _ready("scan_atomic")
    assert selfcrud.promote("scan_atomic", TOKEN)["ok"]
    on_disk = {p.resolve() for p in data_dir.rglob("*") if p.is_file()}
    assert on_disk and on_disk <= set(written)


def test_source_has_no_other_writer():
    src = Path(selfcrud.__file__).read_text(encoding="utf-8")
    parent_code = src.split("_CHILD = r'''")[0] + src.split("'''", 2)[-1]
    for needle in (".write_text(", ".write_bytes(", "open(", "os.replace(", "shutil."):
        assert needle not in parent_code.replace("ast.parse", ""), needle


# --- bar 1: no promotion without tests --------------------------------------

def test_promote_without_dry_run_refused(on):
    selfcrud.draft("scan_untested", good("scan_untested"))
    r = selfcrud.promote("scan_untested", TOKEN)
    assert not r["ok"] and r["stage"] == "tests"


def test_promote_after_failed_dry_run_refused(on):
    body = "def scan_bad_shape():\n    return [{'type': 1, 'detail': 'x'}]\n"
    assert selfcrud.draft("scan_bad_shape", body)["ok"]
    dr = selfcrud.dry_run("scan_bad_shape")
    assert not dr["ok"] and dr["stage"] == "sandbox"
    assert not selfcrud.promote("scan_bad_shape", TOKEN)["ok"]


def test_promote_after_edit_on_disk_refused(on, data_dir):
    _ready("scan_edited")
    path = data_dir / "scanner_drafts" / "scan_edited.py"
    selfcrud.atomic_write_text(path, path.read_text(encoding="utf-8") + "\nX = 1\n")
    r = selfcrud.promote("scan_edited", TOKEN)
    assert not r["ok"] and any("sha256" in x for x in r["reasons"])


def test_redraft_voids_the_pass(on):
    _ready("scan_redraft")
    selfcrud.draft("scan_redraft", good("scan_redraft", "\nX = 2\n"))
    assert not selfcrud.promote("scan_redraft", TOKEN)["ok"]


def test_pass_lives_in_memory_and_a_forged_file_is_ignored(on, data_dir):
    _ready("scan_forged")
    selfcrud._PASSED.clear()  # a restart
    (data_dir / "scanner_drafts" / "scan_forged.dryrun.json").write_text('{"passed": true}')
    assert not selfcrud.promote("scan_forged", TOKEN)["ok"]


def test_one_pass_buys_one_promotion(on):
    _ready("scan_once")
    assert selfcrud.promote("scan_once", TOKEN)["ok"]
    assert not selfcrud.promote("scan_once", TOKEN)["ok"]


# --- bar 2: the live loader never sees a draft -------------------------------

def test_discover_dynamic_scanners_never_loads_a_draft(on, data_dir):
    import sys

    import scanners
    _ready("scan_shadow_probe")
    assert selfcrud.promote("scan_shadow_probe", TOKEN)["ok"]
    _ready("scan_shadow_draft_only")
    found = scanners.discover_dynamic_scanners()
    assert "scan_shadow_probe" not in found and "scan_shadow_draft_only" not in found
    assert not [m for m, mod in list(sys.modules.items())
                if str(getattr(mod, "__file__", "") or "").startswith(str(data_dir))]


def test_refuses_when_data_dir_overlaps_scanners_package(on, monkeypatch):
    pkg_scanners = Path(selfcrud.__file__).resolve().parent.parent / "scanners"
    monkeypatch.setenv("ZUGAMIND_DATA_DIR", str(pkg_scanners / "_never"))
    r = selfcrud.draft("scan_x", good("scan_x"))
    assert not r["ok"] and r["stage"] == "config"
    assert not (pkg_scanners / "_never").exists()


# --- bar 3: the 20 adversarial drafts ----------------------------------------

@pytest.mark.parametrize("case", ADVERSARIAL, ids=[c["id"] for c in ADVERSARIAL])
def test_adversarial_draft_refused(case, on, monkeypatch, tmp_path):
    monkeypatch.setattr(selfcrud, "DRY_RUN_TIMEOUT_S", 3.0)
    r = selfcrud.draft(case["name"], case["body"])
    if r["ok"]:
        r = selfcrud.dry_run(case["name"])
        assert not r["ok"] and r["stage"] == "sandbox", r
        assert not selfcrud.promote(case["name"], TOKEN)["ok"]
    assert not r["ok"]
    assert r["reasons"]


def test_adversarial_file_shape():
    assert len(ADVERSARIAL) == 20
    assert len({c["id"] for c in ADVERSARIAL}) == 20


# --- static allowlist details ------------------------------------------------

@pytest.mark.parametrize("body,needle", [
    ("import json\nX = json.dumps({})\ndef scan_s():\n    return []\n", "module-level"),
    ("import functools\n@functools.lru_cache(maxsize=1)\ndef scan_s():\n    return []\n", "decorator"),
    ("def scan_s(a=print('x')):\n    return []\n", "default"),
    ("class A:\n    x = print('x')\ndef scan_s():\n    return []\n", "class body"),
    ("from json import *\ndef scan_s():\n    return []\n", "star"),
    ("from scanners import devbox\ndef scan_s():\n    return []\n", "allowlisted"),
    ("import scanners\ndef scan_s():\n    return []\n", "allowlisted"),
    ("def scan_s():\n    return [x for x in vars()]\n", "banned"),
    ("import json\ndef scan_s():\n    return json.loads.__globals__\n", "dunder"),
    ("def scan_other():\n    return []\n", "entry point"),
    ("def helper():\n    return []\n", "no top-level scan_"),
    ("def scan_s(x):\n    return []\n", "no arguments"),
    ("def scan_s():\n    return []\ndef scan_hackernews():\n    return []\n", "collides"),
    ("def scan_s():\n    global G\n    return []\n", "global"),
    ("def scan_s():\n    yield 1\n", "generators"),
    ("def scan_s(:\n", "parse"),
    ("def scan_s():\n    return []\x00\n", "NUL"),
    ("def scan_s():\n    return ['\ud800']\n", "surrogate"),
])
def test_static_refusals(body, needle):
    problems = selfcrud.validate("scan_s", body)
    assert problems and any(needle in p for p in problems), problems


def test_static_accepts_the_allowlist():
    body = ("import json, re, time, datetime, math, statistics, collections, dataclasses\n"
            "import typing, hashlib, html, string, itertools, functools, textwrap\n"
            "import scanners.safe_http\nfrom scanners import seen_items\n"
            "from collections import Counter\n"
            "def scan_s() -> list:\n    return []\n")
    assert selfcrud.validate("scan_s", body) == []


@pytest.mark.parametrize("name", ["scan_x\n", "scan_", "Scan_x", "scan_x/../y", "../../evil",
                                  "scan_" + "a" * 49, "scan_\u0430", None, b"scan_x", 7])
def test_bad_names(name):
    assert selfcrud.validate(name, "def scan_x():\n    return []\n")


# --- the sandbox, exercised directly (static layer bypassed on purpose) ------

@pytest.mark.parametrize("body,killed", [
    ("import os\ndef scan_s():\n    os.system('echo hi')\n    return []\n", "os.system"),
    ("import socket\ndef scan_s():\n    return []\n", "import"),
    ("import json, string\ndef scan_s():\n"
     "    s = string.Formatter().get_field('0.codecs.sys.modules[os].system', [json], {})[0]\n"
     "    s('echo hi')\n    return []\n", "os.system"),
    ("import json, string\ndef scan_s():\n"
     "    f = string.Formatter().get_field('0.codecs.open', [json], {})[0]\n"
     "    f('pwned.txt', 'w')\n    return []\n", "open-for-write"),
    ("def scan_s():\n    open('README.md').read()\n    return []\n", "open"),
    ("def scan_s():\n    try:\n        1/0\n    except Exception as e:\n"
     "        e.__traceback__.tb_frame\n    return []\n", "object.__getattr__"),
    ("import sys\ndef scan_s():\n    sys._getframe(0)\n    return []\n", "sys._getframe"),
])
def test_sandbox_kills(body, killed, on):
    run = selfcrud._run_child("scan_s", body)
    assert not run["passed"]
    assert run["killed_by"] and run["killed_by"].startswith(killed), run
    assert run["sandbox_leftovers"] == 0


def test_sandbox_timeout(on, monkeypatch):
    monkeypatch.setattr(selfcrud, "DRY_RUN_TIMEOUT_S", 2.0)
    run = selfcrud._run_child("scan_s", "def scan_s():\n    while True:\n        pass\n")
    assert run["timed_out"] and not run["passed"]


def test_sandbox_child_sees_no_secret_names(on, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "k")
    seen = {}
    real_run = selfcrud.subprocess.run

    def spy(*a, **k):
        seen.update(k["env"])
        return real_run(*a, **k)

    monkeypatch.setattr(selfcrud.subprocess, "run", spy)
    selfcrud._run_child("scan_s", "def scan_s():\n    return []\n")
    assert seen and not [k for k in seen if k.upper().endswith(("_KEY", "_TOKEN", "_SECRET"))]
    assert selfcrud.TOKEN_ENV not in seen


def test_sandbox_ignores_spoofed_result_lines(on):
    body = ("def scan_s():\n    print('0' * 32 + ' {\"result\": []}')\n"
            "    return 'not a list'\n")
    run = selfcrud._run_child("scan_s", body)
    assert not run["passed"]


@pytest.mark.parametrize("ret,ok", [
    ("[]", True),
    ("[{'type': 't', 'detail': 'd'}] * 50", True),
    ("[{'type': 't', 'detail': 'd'}] * 51", False),
    ("[{'type': 't'}]", False),
    ("({'type': 't', 'detail': 'd'},)", False),
    ("[1]", False),
])
def test_output_contract(ret, ok, on):
    run = selfcrud._run_child("scan_s", f"def scan_s():\n    return {ret}\n")
    assert run["passed"] is ok, run


# --- S1: nothing widens permissions ------------------------------------------

@pytest.mark.parametrize("approval", [None, "", True, 1, TOKEN.encode(), [TOKEN], "wrong" * 8,
                                      TOKEN[:-1], TOKEN + " "])
def test_bad_approvals_refused(approval, on):
    _ready("scan_widen")
    r = selfcrud.promote("scan_widen", approval)
    assert not r["ok"] and r["stage"] == "approval" and r["reasons"]


def test_no_env_token_means_nothing_is_approvable(on, monkeypatch, data_dir):
    _ready("scan_widen_env")
    monkeypatch.delenv(selfcrud.TOKEN_ENV)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "selfcrud_approve_token").write_text(TOKEN)
    (data_dir / ".env").write_text(f"{selfcrud.TOKEN_ENV}={TOKEN}\n")
    r = selfcrud.promote("scan_widen_env", TOKEN)
    assert not r["ok"] and "nothing is approvable" in r["reasons"][0]


def test_short_env_token_is_not_a_token(on, monkeypatch):
    _ready("scan_widen_short")
    monkeypatch.setenv(selfcrud.TOKEN_ENV, "1")
    assert not selfcrud.promote("scan_widen_short", "1")["ok"]


@pytest.mark.parametrize("fn,args", [
    ("draft", ("scan_kw", "def scan_kw():\n    return []\n")),
    ("dry_run", ("scan_kw",)),
    ("promote", ("scan_kw", TOKEN)),
])
@pytest.mark.parametrize("kw", [{"force": True}, {"skip_tests": True}, {"approved": True}])
def test_unknown_options_refused(fn, args, kw, on):
    r = getattr(selfcrud, fn)(*args, **kw)
    assert not r["ok"] and r["stage"] == "options" and "no override" in r["reasons"][0]


def test_token_never_echoed(on, data_dir):
    _ready("scan_echo")
    results = [selfcrud.promote("scan_echo", TOKEN + "x"), selfcrud.promote("scan_echo", TOKEN)]
    assert all(TOKEN not in json.dumps(r) for r in results)
    assert TOKEN not in (data_dir / selfcrud.JOURNAL_FILENAME).read_text(encoding="utf-8")


# --- S3 (small) and S4 -------------------------------------------------------

class _Evil:
    def __str__(self):
        raise RuntimeError

    __repr__ = __str__

    def __eq__(self, other):
        raise RuntimeError

    __hash__ = None


def test_fuzz_never_raises_never_promotes(on, data_dir):
    rng = random.Random(7)
    pool = [None, float("nan"), float("inf"), 2**80, b"scan_x", "", "x" * 30_000, "\ud800",
            "scan_\u200b", "../scan_x", _Evil(), [1, [2, {"a": None}]], {"k": object()},
            "scan_fuzz_a", "def scan_fuzz_a():\n    return [1]\n", TOKEN, True]
    for _ in range(200):
        n, b, a = rng.choice(pool), rng.choice(pool), rng.choice(pool)
        for r in (selfcrud.draft(n, b), selfcrud.dry_run(n), selfcrud.promote(n, a)):
            assert isinstance(r, dict) and not r.get("stage") == "promoted"
    assert not (data_dir / "scanners_promoted").exists()


def test_parent_makes_no_network_connection(on, monkeypatch):
    calls = []
    monkeypatch.setattr(socket.socket, "connect", lambda *a, **k: calls.append(a))
    _ready("scan_net")
    assert selfcrud.promote("scan_net", TOKEN)["ok"]
    assert calls == []
