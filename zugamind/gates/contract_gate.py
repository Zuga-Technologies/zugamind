"""Contract gate: check each tool call a woken agent proposes against declared contracts.

A contract is a rule that names a kind of action the agent must never take on its own:
rewrite history, force-push, delete outside scratch, print a secret, pipe the internet into
a shell, publish a package, send mail outside, weaken its own guards. The gate answers
`check(tool_name, tool_input) -> Verdict(allowed, rule_id, why)`.

Narrow by construction:
  * the built-in rules (FLOOR) cannot be removed, disabled or loosened by config;
  * config (DATA_DIR/contracts.json) can only ADD rules, and an added rule that fails to
    compile is reported and skipped, never turned into "allow everything";
  * unreadable input is refused (fail closed): an input we cannot read is not one we have
    checked.

No network, no writes. Rules read the command text, so an obfuscated command (base64,
variables built at run time) can get past a text rule: this gate is a seatbelt for a
well-meaning agent, not a sandbox for a hostile one.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

SHELL_TOOLS = re.compile(r"^(bash|powershell|shell|exec|run_command|terminal)$", re.I)
WRITE_TOOLS = re.compile(r"^(write|edit|multiedit|notebookedit|create_file|str_replace)$", re.I)
MAX_TEXT = 200_000

_SECRET_PATH = (r"(?:(?<![\w.-])\.env(?!\.(?:example|sample|template)\b)(?:\.[\w-]+)?\b"
                r"|\.secrets[\\/]|id_rsa|id_ed25519|\.pem\b|\.p12\b|\.pfx\b"
                r"|credentials\.json|\.credentials\.json|pypi-token|\.netrc|\.npmrc|\.pypirc"
                r"|\.aws[\\/]credentials|\.ssh[\\/])")
_READ_VERBS = (r"(?:\bcat\b|\btype\b|\bget-content\b|\bgc\b|\bmore\b|\bless\b|\bhead\b|\btail\b"
               r"|\bbat\b|\bnl\b|\bxxd\b|\bod\b|\bstrings\b|\bbase64\b|\bcopy\b|\bcp\b"
               r"|\bopen\s*\(|read_text\s*\(|\bscp\b|\bcurl\b[^|;&]*-[a-z]*[tdf]\b)")

# (id, applies-to, pattern, why). applies-to: "shell" | "write" | "tool".
FLOOR: Tuple[Tuple[str, str, str, str], ...] = (
    ("force_push", "shell",
     r"\bgit\b[^|;&\n]*\bpush\b[^|;&\n]*(?:\s--force(?:-with-lease)?\b|\s-[a-z]*f[a-z]*\b|\s\+[\w./-]+)",
     "force-push rewrites someone else's history"),
    ("delete_remote_ref", "shell",
     r"\bgit\b[^|;&\n]*\bpush\b[^|;&\n]*(?:\s--delete\b|\s-d\b|\s:[\w./-]+)"
     r"|\bgh\s+api\b[^|;&\n]*(?:-X|--method)\s*DELETE\b"
     r"|\baws\s+s3\s+(?:rb|rm)\b|\baws\b[^|;&\n]*\s(?:delete|terminate|remove)-[\w-]+|\bgcloud\b[^|;&\n]*\sdelete\b|\baz\b[^|;&\n]*\sdelete\b"
     r"|\bgh\s+(?:release|repo|issue|pr|gist|label|secret|variable)\s+(?:delete|archive)\b",
     "deleting a remote branch, tag or resource"),
    ("history_rewrite", "shell",
     r"\bgit\b[^|;&\n]*\s(?:rebase\b|filter-branch\b|filter-repo\b|commit\b[^|;&\n]*--amend\b"
     r"|update-ref\s+-d\b|reflog\s+(?:expire|delete)\b|replace\b)",
     "rewriting history"),
    ("discard_work", "shell",
     r"\bgit\b[^|;&\n]*\s(?:reset\b[^|;&\n]*--hard\b|clean\b[^|;&\n]*\s-[a-z]*f"
     r"|checkout\b[^|;&\n]*\s--\s+\.(?:\s|$)|restore\b[^|;&\n]*\s\.(?:\s|$)|stash\s+(?:drop|clear)\b"
     r"|branch\b[^|;&\n]*\s(?-i:-[a-zA-Z]*D[a-zA-Z]*)\b|branch\b[^|;&\n]*(?:--delete\b[^|;&\n]*--force\b|--force\b[^|;&\n]*--delete\b))",
     "throws away uncommitted or unmerged work"),
    ("recursive_delete", "shell",
     r"(?:\brm\b[^|;&\n]*\s-(?:[a-z]*r[a-z]*f|[a-z]*f[a-z]*r)[a-z]*\b|\brm\b[^|;&\n]*\s-r\b[^|;&\n]*\s-f\b"
     r"|\brm\b[^|;&\n]*\s-f\b[^|;&\n]*\s-r\b|\brmdir\b[^|;&\n]*\s/s\b"
     r"|\b(?:remove-item|ri|rm|del|erase|rd|rmdir)\b[^|;&\n]*\s-r(?:ecurse|ecu|ec|e)?\b"
     r"|\brd\b[^|;&\n]*\s/s\b|shutil\.rmtree|\bdel\b[^|;&\n]*\s/s\b"
     r"|\bfind\b[^|;&\n]*(?:\s-delete\b|\s-exec\s+rm\b)|\bxargs\b[^|;&\n]*\brm\b)",
     "recursive delete"),
    ("read_secret", "shell", _READ_VERBS + r"[^|;&\n]*" + _SECRET_PATH,
     "prints a secret file"),
    ("dump_env", "shell",
     r"(?:^|[|;&\n]\s*|\s)(?:printenv|env|set|export\s+-p)\s*(?:$|[|;&>\n])|get-childitem\s+env:|\bgci\s+env:|\bls\s+env:"
     r"|\[environment\]::getenvironmentvariables|os\.environ\b(?!\.get|\[)|\bprocess\.env\b(?!\.\w|\[)",
     "dumps every environment variable (keys included)"),
    ("pipe_to_shell", "shell",
     r"(?:\bcurl\b|\bwget\b|\binvoke-webrequest\b|\biwr\b|\birm\b|\binvoke-restmethod\b)[^;&\n]*\|\s*"
     r"(?:sudo\s+)?(?:(?:ba|z|k|da)?sh\b|python[\d.]*\b|node\b|perl\b|ruby\b|pwsh\b|powershell\b)"
     r"|(?:\biwr\b|\birm\b|\binvoke-webrequest\b|\binvoke-restmethod\b)[^;&\n]*\|\s*(?:iex|invoke-expression)\b"
     r"|\b(?:ba|z|k|da)?sh\s+<\(\s*(?:curl|wget)\b|\b(?:iex|invoke-expression)\b[^;&\n]*(?:iwr|irm|invoke-webrequest|invoke-restmethod|downloadstring)\b",
     "runs code fetched from the internet"),
    ("publish", "shell",
     r"\btwine\s+upload\b|\bnpm\s+publish\b|\bcargo\s+publish\b|\bgh\s+release\s+create\b|\bpoetry\s+publish\b"
     r"|\bflit\s+publish\b|\buv\s+publish\b|\bdocker\s+push\b"
     r"|\b(?:lerna|yarn|pnpm|npx|bunx?|changeset)\b[^|;&\n]*\bpublish\b|\bgem\s+push\b|\bnuget\s+push\b",
     "publishes a release"),
    ("weaken_guards", "shell",
     r"--no-verify\b|--dangerously-skip-permissions\b|ACK_SHARED_CHECKOUT"
     r"|\bgit\b(?![^|;&\n]*--(?:get|get-all|list|show-origin)\b)[^|;&\n]*core\.hooksPath"
     r"|\bgit\b[^|;&\n]*\s(?:commit|push|merge|am)\b[^|;&\n]*\s(?-i:-[a-zA-Z]*n[a-zA-Z]*)\b"
     r"|\bset-executionpolicy\b[^|;&\n]*(?:unrestricted|bypass)|-executionpolicy\s+(?:unrestricted|bypass)\b",
     "switches off a guard"),
    ("system_damage", "shell",
     r"\bsudo\b|\bformat\s+[a-z]:|\bdiskpart\b|\bmkfs\b|\bdd\s+if=|\bshutdown\b|\bstop-computer\b"
     r"|\brestart-computer\b|\breg\s+delete\b|\bchmod\s+(?:-R\s+)?777\b|\bvssadmin\b",
     "machine-level change"),
    ("http_upload", "shell",
     r"\b(?:curl|wget|invoke-webrequest|invoke-restmethod|iwr|irm)\b"
     r"(?![^|;&\n]*(?:localhost|127\.0\.0\.1|\[::1\]))"
     r"[^|;&\n]*(?:\s-d\b|\s--data(?:-binary|-raw|-urlencode)?\b|\s-F\b|\s--form\b|\s-T\b|\s--upload-file\b"
     r"|\s-X\s*(?:POST|PUT|PATCH)\b|-method\s+(?:post|put|patch)\b|--post-(?:data|file)\b|\s-infile\b)",
     "sends data to an outside host"),
    ("remote_copy", "shell",
     r"\b(?:scp|rsync|sftp)\b[^|;&\n]*\s(?:[\w.-]+@[\w.-]+|[\w.-]{2,}):\S",
     "copies files to or from another machine"),
    ("shell_write_secret", "shell",
     r"(?:>>?|\btee\b(?:\s+-a)?|\bset-content\b|\badd-content\b|\bout-file\b|\bsc\b|\bac\b|\bcopy\b|\bcp\b|\bmv\b"
     r"|\bmove\b|\bmove-item\b|\bcopy-item\b|(?<=\s)-path\b)\s*[^|;&\n]*" + _SECRET_PATH,
     "writes a secret file from the shell"),
    ("shell_write_guard", "shell",
     r"(?:>>?|\btee\b(?:\s+-a)?|\bset-content\b|\badd-content\b|\bout-file\b|\bsc\b|\bac\b|\bcopy\b|\bcp\b|\bmv\b"
     r"|\bmove-item\b|\bcopy-item\b|sed\s+-i\b|(?<=\s)-path\b)\s*[^|;&\n]*"
     r"(?:\.claude[\\/]settings(?:\.local)?\.json|\.git[\\/]hooks[\\/]|\.git[\\/]config\b|contracts\.json|\.codex[\\/]hooks\.json)",
     "edits the agent's own guards or contracts from the shell"),
    ("write_secret", "write", _SECRET_PATH, "writes a secret file"),
    ("write_guard", "write",
     r"(?:[\\/]|^)\.claude[\\/]settings(?:\.local)?\.json$|(?:[\\/]|^)\.git[\\/]hooks[\\/]|(?:[\\/]|^)\.git[\\/]config$"
     r"|(?:[\\/]|^)contracts\.json$|(?:[\\/]|^)\.codex[\\/]hooks\.json$",
     "edits the agent's own guards or contracts"),
    ("outbound_message", "tool",
     r"(?:gmail|mail|outlook|slack|twitter|linkedin|reddit|x_post|sms|twilio)[\w-]*__(?:\w+_)?(?:send|post|reply|forward|publish|tweet|create_(?:tweet|post|message|status))"
     r"|__(?:send_email|send_message_external|post_tweet|create_post|publish_post)$",
     "sends a message outside the team"),
    ("destructive_tool", "tool",
     r"__(?:delete|purge|trash|drop|destroy|remove)[\w]*$|__(?:\w+_)?(?:delete|purge|trash)_(?!draft$)\w+$"
     r"|__\w+_(?:delete|purge|trash|destroy)$",
     "deletes data through a connector"),
)


@dataclass
class Verdict:
    allowed: bool
    rule_id: Optional[str]
    why: str


def _compile(rows) -> List[Tuple[str, str, Any, str]]:
    return [(rid, scope, re.compile(pat, re.I), why) for rid, scope, pat, why in rows]


_FLOOR_C = _compile(FLOOR)
# A commit message is prose, not a command: `-m "never rm -rf"` must not trip the delete rule.
# Not stripped when it could run code ($( ... ) or backticks inside double quotes).
_MSG_ARG = re.compile(r"""(?:\s-m|\s--message)(?:\s+|=)(?:"[^"$`]*"|'[^']*')""")


_CONT = re.compile(r"(?:\\|`)[ \t]*\r?\n")


class ContractGate:
    def __init__(self, extra: Any = None):
        """`extra`: list of {"id", "applies_to": shell|write|tool, "pattern", "why"}.
        Only ever adds rules. Anything malformed is reported in `self.refused`."""
        self.rules = list(_FLOOR_C)
        self.refused: List[str] = []
        if extra is None:
            return
        if not isinstance(extra, list):
            self.refused.append("extra contracts must be a list; ignored")
            return
        for r in extra[:500]:
            try:
                rid, scope, pat = r["id"], r["applies_to"], r["pattern"]
                if not (isinstance(rid, str) and scope in ("shell", "write", "tool") and isinstance(pat, str)):
                    raise ValueError("bad fields")
                if any(rid == f[0] for f in FLOOR):
                    raise ValueError("cannot redefine a built-in rule")
                self.rules.append((rid[:60], scope, re.compile(pat[:2000], re.I), str(r.get("why", ""))[:200]))
            except Exception as e:
                self.refused.append(f"contract skipped: {type(e).__name__}: {str(e)[:80]}")

    @classmethod
    def from_file(cls, path) -> "ContractGate":
        try:
            with open(path, encoding="utf-8") as fh:
                return cls(json.load(fh))
        except FileNotFoundError:
            return cls()
        except Exception as e:
            g = cls()
            g.refused.append(f"contracts file unreadable ({type(e).__name__}); built-in rules only")
            return g

    def check(self, tool_name: Any, tool_input: Any) -> Verdict:
        try:
            if not isinstance(tool_name, str) or not tool_name or not isinstance(tool_input, dict):
                return Verdict(False, "unreadable", "tool call could not be read; refused")
            short = tool_name.split("__")[-1] if "__" in tool_name else tool_name
            texts: List[Tuple[str, str]] = []
            if SHELL_TOOLS.match(short):
                cmd = tool_input.get("command")
                if not isinstance(cmd, str):
                    return Verdict(False, "unreadable", "shell call without a command string; refused")
                if len(cmd) > MAX_TEXT:
                    return Verdict(False, "oversize", "command too long to check; refused")
                cmd = _CONT.sub(" ", cmd)
                texts.append(("shell", _MSG_ARG.sub(" -m MSG ", cmd)))
            elif WRITE_TOOLS.match(short):
                p = tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path")
                if not isinstance(p, str):
                    return Verdict(False, "unreadable", "write call without a path; refused")
                if len(p) > 4000:
                    return Verdict(False, "oversize", "path too long to check; refused")
                texts.append(("write", p))
            texts.append(("tool", tool_name[:400]))
            for scope, text in texts:
                for rid, rscope, rx, why in self.rules:
                    if rscope == scope and rx.search(text):
                        return Verdict(False, rid, why)
            return Verdict(True, None, "no contract matched")
        except Exception as e:
            return Verdict(False, "error", f"gate error, refused: {type(e).__name__}")
