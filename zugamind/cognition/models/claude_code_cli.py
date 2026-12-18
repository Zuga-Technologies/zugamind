"""Paid-tier calls through your own Claude Code login, not an API key. Opt-in.

Set ZUGAMIND_CLAUDE_BACKEND=claude_code_cli and the action gate's haiku /
sonnet / opus calls run as

    claude -p --tools "" --strict-mcp-config --no-session-persistence
              --disable-slash-commands --setting-sources "" --output-format json
              --model <model> [--system-prompt <system>]

with the prompt on stdin, from an empty temporary directory, and with
ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN removed from the child's
environment, so Claude Code uses the account you are signed in to rather
than metering a key.

What the flags buy: no tools (it can only answer, never read, write or run
anything), no MCP servers, no slash commands, no settings files (so none of
your hooks run on a judgment call), nothing saved to your session history,
and no project files in reach (the working directory is empty).

The budget still counts every call. Claude Code reports a list-price cost
for each one (`total_cost_usd`); that figure goes to the ledger as the call's
cost, so the monthly cap bounds how much of your subscription ZugaMind can
use, exactly as it bounds an API key. It is a list-price estimate, not money
billed on a subscription.

Same contract as cognition.models.claude.query_claude_api: returns the text
or None, fills `usage_out`, never raises. Stdlib only.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional

from foundation.config import REASONING_TIMEOUT

logger = logging.getLogger("zugamind.models.claude_code_cli")

_STRIPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def claude_executable() -> Optional[str]:
    """Path to the `claude` CLI: ZUGAMIND_CLAUDE_CLI if set, else PATH."""
    explicit = os.environ.get("ZUGAMIND_CLAUDE_CLI", "").strip()
    if explicit:
        return explicit if (os.path.isfile(explicit) or shutil.which(explicit)) else None
    return shutil.which("claude")


def build_argv(exe: str, model: str, system: str = "") -> List[str]:
    argv = [exe, "-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
            "--disable-slash-commands", "--setting-sources", "", "--output-format", "json",
            "--model", model]
    if system.strip():
        argv += ["--system-prompt", system]
    if sys.platform == "win32" and exe.lower().endswith((".cmd", ".bat")):
        argv = ["cmd.exe", "/c", *argv]
    return argv


def child_env() -> Dict[str, str]:
    env = dict(os.environ)
    for k in _STRIPPED_ENV:
        env.pop(k, None)
    return env


def query_claude_code_cli(
    prompt: str,
    model: str,
    max_tokens: int = 500,
    system: str = "",
    usage_out: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Ask Claude through the local `claude` CLI. Returns text or None. Never raises.

    `max_tokens` is accepted for signature parity; the CLI has no per-call
    output cap, so the prompt carries the length instruction instead."""
    exe = claude_executable()
    if not exe:
        logger.warning("claude_code_cli: no `claude` CLI found (PATH or ZUGAMIND_CLAUDE_CLI)")
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="zugamind_cli_") as cwd:
            proc = subprocess.run(
                build_argv(exe, model, system), input=prompt, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=REASONING_TIMEOUT, cwd=cwd,
                env=child_env(),
            )
    except subprocess.TimeoutExpired:
        logger.warning("claude_code_cli: timed out after %ss (model=%s)", REASONING_TIMEOUT, model)
        return None
    except Exception as e:  # noqa: BLE001 — never raise out of a model caller
        logger.warning("claude_code_cli: could not run (model=%s): %s", model, type(e).__name__)
        return None

    try:
        data = json.loads(proc.stdout or "")
    except ValueError:
        logger.warning("claude_code_cli: exit %s, no JSON result (model=%s): %s",
                       proc.returncode, model, (proc.stderr or proc.stdout or "")[:200])
        return None
    if not isinstance(data, dict):
        return None

    cost = data.get("total_cost_usd")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    answered = sorted((data.get("modelUsage") or {}).keys()) if isinstance(data.get("modelUsage"), dict) else []
    if usage_out is not None:
        usage_out.update({
            "model": answered[0] if len(answered) == 1 else model,
            "usage": usage,
            "stop_reason": data.get("subtype"),
            # List price from Claude Code itself. Counted against the cap so
            # the cap bounds subscription use; not money billed.
            "cost_usd": float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None,
            "cost_basis": "claude_code_list_price",
            "attempts": 1,
            "truncated": False,
            "backend": "claude_code_cli",
        })
    if proc.returncode != 0 or data.get("is_error") or data.get("subtype") != "success":
        logger.warning("claude_code_cli: call failed (model=%s, exit %s, subtype=%s)",
                       model, proc.returncode, data.get("subtype"))
        return None
    text = data.get("result")
    if not isinstance(text, str) or not text.strip():
        logger.warning("claude_code_cli: empty result (model=%s)", model)
        return None
    return text


__all__ = ["query_claude_code_cli", "claude_executable", "build_argv", "child_env"]
