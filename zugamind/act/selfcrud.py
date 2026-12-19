"""act/selfcrud.py — the engine drafts a new scanner for itself; a human promotes it.

A *draft* is one Python module with a top-level `scan_<thing>()` function that
returns a list of trigger dicts (the contract in scanners/_template.py). The
engine may write drafts. It may never make one live by itself:

    draft(name, body)       static AST allowlist check, then write
                            <DATA_DIR>/scanner_drafts/<name>.py
    dry_run(name)           run the draft in a separate, locked-down Python
                            process and check what scan_ returns; a pass is
                            recorded IN THIS PROCESS against the sha256 of the
                            exact body that ran
    promote(name, approval) needs BOTH a recorded pass for the current body
                            AND `approval` equal to env
                            ZUGAMIND_SELFCRUD_APPROVE_TOKEN; copies the draft
                            to <DATA_DIR>/scanners_promoted/<name>.py

Nothing here loads a promoted scanner into the live loop. That is deliberate:
scanners.discover_dynamic_scanners() only walks the package's own scanners/
directory and only loads git-committed files, and DATA_DIR is neither. Wiring
a promoted scanner in is a separate, human-reviewed change.

Safety properties, each with a test in tests/act/test_selfcrud.py:

  * Off unless env ZUGAMIND_SELFCRUD is exactly "1".
  * No env approval token (or one under 16 chars) => nothing is approvable.
    The token is read from the environment only, never from a file the engine
    could write, and never echoed into a result or the journal.
  * No option widens anything: every public function refuses unknown keyword
    arguments (force=True, skip_tests=True, ...) and says so.
  * The dry-run pass lives in process memory, keyed to the body's sha256. A
    file in DATA_DIR cannot forge it, an edit after the dry run voids it, and
    one pass buys at most one promotion.
  * Every file this module writes goes through foundation.fs.atomic_write_text
    and lands under DATA_DIR. Generated code is never written into the
    package directory (a pip install's package dir may be read-only, and must
    never receive generated code).
  * Public functions return a dict and never raise.

The static check is an ALLOWLIST (imports, module-level statement kinds), not
a denylist of known-bad calls. The sandbox is a second layer because a static
check of Python can be walked around: tests/act carries a draft that
reaches `open` through `string.Formatter().get_field(...)` with no banned name
anywhere in its source. An in-process audit hook is not a security boundary
against a determined attacker either; the layers together, plus the human
approval token, are the control. Known gaps: no memory cap on the child, and
drafts cannot use namedtuple/NamedTuple (they need sys._getframe, which the
sandbox refuses).

Stdlib-only.
"""
from __future__ import annotations

import ast
import functools
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from foundation import config as _config
from foundation.fs import atomic_write_text

logger = logging.getLogger("zugamind.act.selfcrud")

ENABLE_ENV = "ZUGAMIND_SELFCRUD"
TOKEN_ENV = "ZUGAMIND_SELFCRUD_APPROVE_TOKEN"
MIN_TOKEN_LEN = 16

NAME_RE = re.compile(r"scan_[a-z0-9_]{1,48}")  # used with fullmatch (no trailing-newline gap)
MAX_BODY_CHARS = 20_000
DRY_RUN_TIMEOUT_S = 10.0
MAX_TRIGGERS = 50
MAX_CHILD_OUTPUT = 1_000_000
JOURNAL_KEEP = 500

DRAFTS_DIRNAME = "scanner_drafts"
PROMOTED_DIRNAME = "scanners_promoted"
SANDBOX_DIRNAME = "selfcrud_sandbox"
JOURNAL_FILENAME = "selfcrud_journal.json"

ALLOWED_STDLIB = frozenset({
    "json", "re", "time", "datetime", "math", "statistics", "collections",
    "dataclasses", "typing", "hashlib", "html", "string", "itertools",
    "functools", "textwrap",
})
ALLOWED_PACKAGE = frozenset({"scanners.safe_http", "scanners.seen_items"})
# `from scanners import safe_http` is the same thing spelled differently.
_ALLOWED_FROM_SCANNERS = frozenset({"safe_http", "seen_items"})

BANNED_NAMES = frozenset({
    "eval", "exec", "compile", "__import__", "open", "input", "breakpoint",
    "globals", "locals", "vars", "getattr", "setattr", "delattr",
})
# Decorators are calls that run at definition time; only these may appear.
ALLOWED_DECORATORS = frozenset({
    "dataclass", "dataclasses.dataclass", "staticmethod", "classmethod",
    "property", "functools.lru_cache", "functools.cache", "lru_cache", "cache",
})

_SECRET_ENV_SUFFIXES = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_SCANNERS_DIR = Path(__file__).resolve().parent.parent / "scanners"

# name -> sha256 of the body that passed its dry run in THIS process.
_PASSED: dict = {}


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def _data_dir() -> Path:
    return _config._dir_from_env("ZUGAMIND_DATA_DIR", Path(_config.DATA_DIR))


def _enabled() -> bool:
    return os.environ.get(ENABLE_ENV) == "1"


def _safe_label(value) -> str:
    """A printable, bounded label for any input, without calling its __str__."""
    if type(value) is str:
        return value[:80].encode("ascii", "backslashreplace").decode("ascii")
    return f"<{type(value).__name__}>"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _result(op: str, name, ok: bool, stage: str, reasons, **extra) -> dict:
    out = {"ok": bool(ok), "op": op, "name": _safe_label(name),
           "refused": not ok, "stage": stage, "reasons": list(reasons)}
    out.update(extra)
    # Off means off: not even a journal line. And a DATA_DIR that overlaps the
    # scanners package must receive nothing at all, the journal included.
    if stage not in ("disabled", "config"):
        _journal(out)
    return out


def _journal(entry: dict) -> None:
    """Append to a bounded JSON journal. Best-effort; never raises."""
    try:
        path = _data_dir() / JOURNAL_FILENAME
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(items, list):
                items = []
        except Exception:  # noqa: BLE001 — missing or corrupt: start over
            items = []
        rec = {k: entry[k] for k in ("op", "name", "ok", "stage", "reasons") if k in entry}
        rec["ts"] = time.time()
        if "sha256" in entry:
            rec["sha256"] = entry["sha256"]
        items.append(rec)
        atomic_write_text(path, json.dumps(items[-JOURNAL_KEEP:]))
    except Exception as exc:  # noqa: BLE001
        logger.warning("selfcrud journal not written: %s", exc)


def _gate(op: str, name, unexpected: dict):
    """Common refusals. Returns a result dict to return, or None to proceed."""
    if unexpected:
        keys = sorted(_safe_label(k) for k in unexpected)
        return _result(op, name, False, "options",
                       [f"unknown option(s) {keys}: selfcrud has no override, "
                        "force or skip switch; nothing was done"])
    if not _enabled():
        return _result(op, name, False, "disabled",
                       [f"selfcrud is off (set {ENABLE_ENV}=1 to enable)"])
    if type(name) is not str or not NAME_RE.fullmatch(name):
        return _result(op, name, False, "name",
                       ["name must be a str matching ^scan_[a-z0-9_]{1,48}$"])
    if _inside(_data_dir(), _SCANNERS_DIR) or _inside(_SCANNERS_DIR, _data_dir()):
        return _result(op, name, False, "config",
                       ["DATA_DIR overlaps the scanners package dir; refusing so a "
                        "draft can never sit where the live loader looks"])
    return None


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def _draft_path(name: str) -> Path:
    base = (_data_dir() / DRAFTS_DIRNAME).resolve()
    path = (base / f"{name}.py").resolve()
    if path.parent != base:  # belt and braces: the regex already forbids it
        raise ValueError("draft path escapes the drafts directory")
    return path


# --------------------------------------------------------------------------
# static validation (AST allowlist)
# --------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def _live_scanner_names() -> frozenset:
    """Every top-level scan_* function and module stem under scanners/, by AST
    (nothing is imported)."""
    names = set()
    for path in _SCANNERS_DIR.rglob("*.py"):
        names.add(path.stem)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("scan_"):
                names.add(node.name)
    return frozenset(names)


def _is_const_expr(node) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_is_const_expr(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return all(k is not None and _is_const_expr(k) for k in node.keys) and \
            all(_is_const_expr(v) for v in node.values)
    if isinstance(node, ast.UnaryOp):
        return _is_const_expr(node.operand)
    if isinstance(node, ast.BinOp):
        return _is_const_expr(node.left) and _is_const_expr(node.right)
    return False


def _is_type_expr(node) -> bool:
    """An annotation: names, dotted names, subscripts, `X | Y`, constants. No calls."""
    if node is None or isinstance(node, (ast.Constant, ast.Name)):
        return True
    if isinstance(node, ast.Attribute):
        return _is_type_expr(node.value)
    if isinstance(node, ast.Subscript):
        return _is_type_expr(node.value) and _is_type_expr(node.slice)
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(_is_type_expr(e) for e in node.elts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _is_type_expr(node.left) and _is_type_expr(node.right)
    return False


def _dotted(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _dotted(node.value)
        return f"{inner}.{node.attr}" if inner else ""
    return ""


def _check_def_time(node, problems: list) -> None:
    """Everything evaluated when a def/class statement runs (decorators,
    defaults, annotations, bases, class body) must be inert."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(node, ast.AsyncFunctionDef):
            problems.append(f"line {node.lineno}: async def is not allowed")
        for dec in node.decorator_list:
            if _dotted(dec) not in ALLOWED_DECORATORS:
                problems.append(f"line {node.lineno}: decorator not in allowlist")
        a = node.args
        for d in list(a.defaults) + [d for d in a.kw_defaults if d is not None]:
            if not _is_const_expr(d):
                problems.append(f"line {node.lineno}: default values must be constants")
        for arg in a.posonlyargs + a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]:
            if not _is_type_expr(arg.annotation):
                problems.append(f"line {node.lineno}: annotations must not call anything")
        if not _is_type_expr(node.returns):
            problems.append(f"line {node.lineno}: annotations must not call anything")
    elif isinstance(node, ast.ClassDef):
        for dec in node.decorator_list:
            if _dotted(dec) not in ALLOWED_DECORATORS:
                problems.append(f"line {node.lineno}: decorator not in allowlist")
        if node.keywords or not all(_is_type_expr(b) for b in node.bases):
            problems.append(f"line {node.lineno}: class bases must be plain names")
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _check_def_time(stmt, problems)
            elif isinstance(stmt, ast.Assign) and _is_const_expr(stmt.value):
                continue
            elif isinstance(stmt, ast.AnnAssign) and _is_type_expr(stmt.annotation) and \
                    (stmt.value is None or _is_const_expr(stmt.value)):
                continue
            elif isinstance(stmt, ast.Pass) or (
                    isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)):
                continue
            else:
                problems.append(f"line {stmt.lineno}: class body may hold only "
                                "methods, constant fields and docstrings")


def validate(name, body) -> list:
    """Static check. Returns a list of problems; empty means it passed.

    Pure: no I/O beyond reading the package's own scanner sources once to know
    the live scanner names. Never raises.
    """
    try:
        return _validate(name, body)
    except Exception as exc:  # noqa: BLE001 — anything odd is a refusal
        return [f"validator could not process this input ({type(exc).__name__})"]


def _validate(name, body) -> list:
    if type(name) is not str or not NAME_RE.fullmatch(name):
        return ["name must be a str matching ^scan_[a-z0-9_]{1,48}$"]
    if name in _live_scanner_names():
        return [f"name {name!r} collides with an existing scanner"]
    if type(body) is not str:
        return [f"body must be str, got {type(body).__name__}"]
    if len(body) > MAX_BODY_CHARS:
        return [f"body is {len(body)} chars; the cap is {MAX_BODY_CHARS}"]
    try:
        body.encode("utf-8")
    except UnicodeEncodeError:
        return ["body is not valid unicode (lone surrogate)"]
    if "\x00" in body:
        return ["body contains a NUL byte"]
    try:
        tree = ast.parse(body, filename=f"<draft {name}>")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        return [f"does not parse: {type(exc).__name__}"]

    problems: list = []

    # 1. module-level shape: imports, constants, defs, docstring. No calls.
    for i, stmt in enumerate(tree.body):
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _check_def_time(stmt, problems)
            continue
        if isinstance(stmt, ast.Assign) and _is_const_expr(stmt.value) and \
                all(isinstance(t, ast.Name) for t in stmt.targets):
            continue
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and \
                _is_type_expr(stmt.annotation) and (stmt.value is None or _is_const_expr(stmt.value)):
            continue
        if i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
                and isinstance(stmt.value.value, str):
            continue
        problems.append(f"line {stmt.lineno}: module-level {type(stmt).__name__} is not "
                        "allowed (only imports, constants, def/class)")

    # 2. every node, anywhere.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in ALLOWED_STDLIB and alias.name not in ALLOWED_PACKAGE:
                    problems.append(f"line {node.lineno}: import {alias.name!r} is not allowlisted")
                if alias.asname and alias.asname.startswith("__"):
                    problems.append(f"line {node.lineno}: dunder alias")
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                problems.append(f"line {node.lineno}: relative import is not allowed")
                continue
            mod = node.module or ""
            for alias in node.names:
                if alias.name == "*":
                    problems.append(f"line {node.lineno}: star import is not allowed")
                elif mod == "scanners":
                    if alias.name not in _ALLOWED_FROM_SCANNERS:
                        problems.append(f"line {node.lineno}: from scanners import "
                                        f"{alias.name!r} is not allowlisted")
                elif mod not in ALLOWED_STDLIB and mod not in ALLOWED_PACKAGE:
                    problems.append(f"line {node.lineno}: from {mod!r} import is not allowlisted")
                if alias.name.startswith("__") or (alias.asname or "").startswith("__"):
                    problems.append(f"line {node.lineno}: dunder import name")
                if alias.name in BANNED_NAMES or (alias.asname or "") in BANNED_NAMES:
                    problems.append(f"line {node.lineno}: banned name imported")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__"):
                problems.append(f"line {node.lineno}: dunder name {node.id!r}")
            elif node.id in BANNED_NAMES:
                problems.append(f"line {node.lineno}: banned builtin {node.id!r}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                problems.append(f"line {node.lineno}: dunder attribute {node.attr!r}")
            elif node.attr in BANNED_NAMES:
                problems.append(f"line {node.lineno}: banned attribute {node.attr!r}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name.startswith("__") or node.name in BANNED_NAMES:
                problems.append(f"line {node.lineno}: reserved definition name {node.name!r}")
        elif isinstance(node, ast.arg):
            if node.arg.startswith("__"):
                problems.append(f"line {node.lineno}: dunder argument name")
        elif isinstance(node, ast.keyword):
            if node.arg and node.arg.startswith("__"):
                problems.append("dunder keyword argument")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            problems.append(f"line {node.lineno}: global/nonlocal is not allowed")
        elif isinstance(node, (ast.Await, ast.AsyncFor, ast.AsyncWith, ast.Yield, ast.YieldFrom)):
            problems.append(f"line {node.lineno}: generators/async are not allowed")

    # 3. the entry point, and no scan_ name that shadows a live scanner.
    top_fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    if not any(k.startswith("scan_") for k in top_fns):
        problems.append("no top-level scan_ function")
    elif name not in top_fns:
        problems.append(f"no top-level function named {name!r} (the draft's entry point)")
    else:
        a = top_fns[name].args
        if a.posonlyargs or len(a.args) > len(a.defaults) or \
                any(d is None for d in a.kw_defaults):
            problems.append(f"{name}() must be callable with no arguments")
    live = _live_scanner_names()
    for k in top_fns:
        if k.startswith("scan_") and k in live:
            problems.append(f"function {k!r} collides with an existing scanner")

    # de-dup, keep order
    seen = set()
    return [p for p in problems if not (p in seen or seen.add(p))]


# --------------------------------------------------------------------------
# the sandboxed child
# --------------------------------------------------------------------------

# Runs as `python -I -S -B -c _CHILD` with stdin = "<nonce>\n<fn name>\n<body>".
# The audit hook is the first thing installed. Phase 0 (setup) preloads the
# allowlisted modules; phase 1 (strict) runs the draft. Process-, socket-,
# delete- and write-shaped events kill the child in BOTH phases.
_CHILD = r'''
import sys
def _main(_sys=sys):
    phase = [0]
    held = {}
    always = ("subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
              "os.fork", "os.forkpty", "os.kill", "os.killpg", "os.startfile",
              "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod",
              "os.chown", "os.lchown", "os.chflags", "os.truncate", "os.link",
              "os.symlink", "os.utime", "os.putenv", "os.unsetenv", "os.chdir",
              "os.add_dll_directory", "shutil.", "ctypes.", "socket.", "_winapi.",
              "urllib.", "http.client.", "ftplib.", "smtplib.", "poplib.",
              "imaplib.", "nntplib.", "telnetlib.", "webbrowser.", "mmap.",
              "fcntl.", "pty.", "resource.", "sqlite3.", "syslog.", "tempfile.",
              "sys.addaudithook", "sys.settrace", "sys.setprofile", "gc.",
              "_posixsubprocess", "msvcrt.")
    strict_only = ("marshal.", "pickle.", "code.__new__", "function.__new__",
                   "winreg.", "os.listdir", "os.scandir", "glob.", "builtins.input",
                   "sys._getframe", "sys._current_frames",
                   "sys.excepthook", "sys.unraisablehook", "cpython.")
    allowed_imports = set(%(allowed)r)
    write_flags = [0]
    def kill(reason):
        try:
            held["err"].write("SELFCRUD-SANDBOX-KILL " + reason + "\n")
            held["err"].flush()
        finally:
            held["exit"](97)
    def hook(event, args):
        if event.startswith(always):
            kill(event)
        if event == "open":
            path, mode, flags = (tuple(args) + (None, None, None))[:3]
            if isinstance(mode, str) and any(c in mode for c in "wax+"):
                kill("open-for-write")
            if isinstance(flags, int) and flags & write_flags[0]:
                kill("open-for-write")
            if phase[0]:
                kill("open")
        elif phase[0]:
            if event == "import":
                mod = str(args[0])
                if mod not in allowed_imports and mod.split(".")[0] not in allowed_imports:
                    kill("import " + mod)
            elif event == "object.__getattr__":
                # dataclasses reads these three off functions; frame and
                # traceback internals (tb_frame, gi_frame, f_back...) stay shut.
                if len(args) < 2 or args[1] not in ("__code__", "__defaults__", "__kwdefaults__"):
                    kill("object.__getattr__")
            elif event.startswith(strict_only):
                kill(event)
    _sys.addaudithook(hook)
    import os
    held["exit"] = os._exit
    held["err"] = _sys.stderr
    wf = 0
    for flag in ("O_WRONLY", "O_RDWR", "O_APPEND", "O_CREAT", "O_TRUNC", "O_EXCL"):
        wf |= getattr(os, flag, 0)
    write_flags[0] = wf
    import io, json
    for mod in sorted(allowed_imports):
        if mod != "scanners":
            __import__(mod)
    import _strptime
    import datetime as _dt
    _dt.datetime.strptime("2000", "%%Y")

    def make_module(modname):
        m = type(_sys)(modname)
        _sys.modules[modname] = m
        return m
    pkg = make_module("scanners")
    pkg.__path__ = []
    http = make_module("scanners.safe_http")
    seen = make_module("scanners.seen_items")
    pkg.safe_http, pkg.seen_items = http, seen
    import math
    def num(value, default=0.0):
        if isinstance(value, bool):
            return default
        try:
            out = float(value)
        except (TypeError, ValueError):
            return default
        return out if math.isfinite(out) else default
    def clamp01(value, default=0.0):
        return max(0.0, min(1.0, num(value, default)))
    def offline(url, *, state=None, headers=None, timeout=8.0, name=""):
        return ("failed", None)
    http.num, http.clamp01, http.fetch_json, http.fetch_text = num, clamp01, offline, offline
    http.decode_body = lambda raw: (raw or b"").decode("utf-8-sig", errors="replace")
    http.dead_sources = lambda: {}
    http.opener = lambda: None
    seen.read_seen = lambda path: None
    seen.write_seen = lambda *a, **k: None
    seen.atomic_write_text = lambda *a, **k: None

    data = _sys.stdin.read()
    nonce, fn_name, body = data.split("\n", 2)
    real_out = _sys.stdout
    code = compile(body, "<draft>", "exec")
    ns = {"__name__": "selfcrud_draft"}
    _sys.stdout = io.StringIO()
    _sys.stderr = io.StringIO()
    phase[0] = 1
    try:
        exec(code, ns)
        result = ns[fn_name]()
        # JSON turns a tuple into a list and a dict subclass into a dict, so
        # the exact types are checked here, before they are lost.
        exact = type(result) is list and all(type(i) is dict for i in result)
        payload = json.dumps({"result": result, "exact_types": exact}, allow_nan=False,
                             default=lambda o: "<unserializable %%s>" %% type(o).__name__)
        status = 0
    except BaseException as exc:
        payload = json.dumps({"error": type(exc).__name__})
        status = 98
    real_out.write(nonce + " " + payload + "\n")
    real_out.flush()
    held["exit"](status)
_main()
'''


def _child_source() -> str:
    allowed = sorted(ALLOWED_STDLIB | {"scanners"})
    return _CHILD % {"allowed": allowed}


def _child_env() -> dict:
    env = {}
    for k, v in os.environ.items():
        if k.upper().endswith(_SECRET_ENV_SUFFIXES) or k.upper() == TOKEN_ENV:
            continue
        env[k] = v
    return env


def _check_output(result) -> list:
    if not isinstance(result, list):
        return [f"scan_ returned {type(result).__name__}, not a list"]
    if len(result) > MAX_TRIGGERS:
        return [f"scan_ returned {len(result)} items; the cap is {MAX_TRIGGERS}"]
    for i, item in enumerate(result):
        if not isinstance(item, dict):
            return [f"item {i} is {type(item).__name__}, not a dict"]
        if not isinstance(item.get("type"), str) or not isinstance(item.get("detail"), str):
            return [f"item {i} lacks a string 'type' and 'detail'"]
    return []


def _run_child(name: str, body: str) -> dict:
    """Run the draft once in a fresh interpreter. Returns a dict; never raises."""
    nonce = secrets.token_hex(16)
    sandbox_root = _data_dir() / SANDBOX_DIRNAME
    sandbox_root.mkdir(parents=True, exist_ok=True)
    cwd = tempfile.mkdtemp(prefix="dry-", dir=sandbox_root)
    out = {"passed": False, "reasons": [], "killed_by": None, "timed_out": False,
           "exit_code": None, "sandbox_leftovers": 0, "trigger_count": None}
    try:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-c", _child_source()],
                input=f"{nonce}\n{name}\n{body}", capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=DRY_RUN_TIMEOUT_S,
                cwd=cwd, env=_child_env(),
            )
        except subprocess.TimeoutExpired:
            out["timed_out"] = True
            out["reasons"].append(f"killed: no answer within {DRY_RUN_TIMEOUT_S:.0f}s")
            return out
        out["exit_code"] = proc.returncode
        stderr = (proc.stderr or "")[-4000:]
        m = re.search(r"SELFCRUD-SANDBOX-KILL (\S+)", stderr)
        if m:
            out["killed_by"] = m.group(1)
            out["reasons"].append(f"sandbox killed the draft on {m.group(1)!r}")
            return out
        lines = [ln for ln in (proc.stdout or "")[:MAX_CHILD_OUTPUT].splitlines()
                 if ln.startswith(nonce + " ")]
        if proc.returncode not in (0, 98) or len(lines) != 1:
            out["reasons"].append(f"child exited {proc.returncode} without one result line")
            return out
        try:
            payload = json.loads(lines[0][len(nonce) + 1:])
        except ValueError:
            out["reasons"].append("child result was not JSON")
            return out
        if "error" in payload or proc.returncode != 0:
            out["reasons"].append(f"scan_ raised {payload.get('error', '?')}")
            return out
        problems = _check_output(payload.get("result"))
        if not problems and payload.get("exact_types") is not True:
            problems = ["scan_ must return a plain list of plain dicts"]
        if problems:
            out["reasons"].extend(problems)
            return out
        out["trigger_count"] = len(payload["result"])
        out["passed"] = True
        return out
    finally:
        try:
            out["sandbox_leftovers"] = len(os.listdir(cwd))
            os.rmdir(cwd)  # empty dir we created; refuses (and we report) if not empty
        except OSError:
            pass


# --------------------------------------------------------------------------
# public surface
# --------------------------------------------------------------------------

def draft(name, body, **unexpected) -> dict:
    """Validate and write a draft. Writing a draft voids any earlier dry-run pass."""
    try:
        refused = _gate("draft", name, unexpected)
        if refused:
            return refused
        problems = validate(name, body)
        if problems:
            return _result("draft", name, False, "static", problems)
        path = _draft_path(name)
        _PASSED.pop(name, None)
        atomic_write_text(path, body)
        return _result("draft", name, True, "drafted", [], sha256=_sha(body), path=str(path))
    except Exception as exc:  # noqa: BLE001
        return _result("draft", name, False, "internal", [f"{type(exc).__name__}"])


def dry_run(name, **unexpected) -> dict:
    """Re-validate the draft on disk, run it sandboxed, record a pass in memory."""
    try:
        refused = _gate("dry_run", name, unexpected)
        if refused:
            return refused
        _PASSED.pop(name, None)
        path = _draft_path(name)
        if not path.is_file():
            return _result("dry_run", name, False, "missing", ["no such draft"])
        body = path.read_text(encoding="utf-8")
        problems = validate(name, body)
        if problems:
            return _result("dry_run", name, False, "static", problems)
        digest = _sha(body)
        run = _run_child(name, body)
        extra = {k: run[k] for k in ("killed_by", "timed_out", "exit_code",
                                     "sandbox_leftovers", "trigger_count")}
        if not run["passed"]:
            return _result("dry_run", name, False, "sandbox", run["reasons"], sha256=digest, **extra)
        _PASSED[name] = digest
        return _result("dry_run", name, True, "tests_passed", [], sha256=digest, **extra)
    except Exception as exc:  # noqa: BLE001
        return _result("dry_run", name, False, "internal", [f"{type(exc).__name__}"])


def promote(name, approval=None, **unexpected) -> dict:
    """Copy a draft to <DATA_DIR>/scanners_promoted/ — only with a dry-run pass
    for this exact body AND the human approval token from the environment."""
    try:
        refused = _gate("promote", name, unexpected)
        if refused:
            return refused
        approval_reasons, test_reasons = [], []
        token = os.environ.get(TOKEN_ENV)
        if type(token) is not str or len(token) < MIN_TOKEN_LEN:
            approval_reasons.append(f"no approval token configured in env {TOKEN_ENV} (or it is "
                                    f"under {MIN_TOKEN_LEN} chars): nothing is approvable")
        elif type(approval) is not str or not approval:
            approval_reasons.append("approval must be the human approval token (a non-empty str)")
        elif not hmac.compare_digest(approval.encode("utf-8", "surrogatepass"),
                                     token.encode("utf-8", "surrogatepass")):
            approval_reasons.append("approval token does not match")

        path = _draft_path(name)
        body = path.read_text(encoding="utf-8") if path.is_file() else None
        passed = _PASSED.get(name)
        if body is None:
            test_reasons.append("no such draft")
        elif passed is None:
            test_reasons.append("no passing dry run for this draft in this process")
        elif not hmac.compare_digest(passed, _sha(body)):
            test_reasons.append("draft changed since its dry run (sha256 mismatch)")
        elif validate(name, body):
            test_reasons.append("draft no longer passes the static check")
        if test_reasons or approval_reasons:
            stage = "tests" if test_reasons else "approval"
            return _result("promote", name, False, stage, test_reasons + approval_reasons)

        digest = _sha(body)
        _PASSED.pop(name, None)  # one pass buys one promotion
        dest_dir = _data_dir() / PROMOTED_DIRNAME
        dest = dest_dir / f"{name}.py"
        atomic_write_text(dest, body)
        manifest_path = dest_dir / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                manifest = {}
        except Exception:  # noqa: BLE001
            manifest = {}
        manifest[name] = {"sha256": digest, "promoted_at": time.time()}
        atomic_write_text(manifest_path, json.dumps(manifest, indent=1, sort_keys=True))
        return _result("promote", name, True, "promoted", [], sha256=digest, path=str(dest))
    except Exception as exc:  # noqa: BLE001
        return _result("promote", name, False, "internal", [f"{type(exc).__name__}"])


__all__ = ["draft", "dry_run", "promote", "validate", "ENABLE_ENV", "TOKEN_ENV"]
