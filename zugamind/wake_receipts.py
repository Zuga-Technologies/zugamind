"""`zugamind receipts`: how often ZugaMind woke your agent, versus a cron.

Reads your own journal (every segment: journal.jsonl, journal.1.jsonl and
the archives) and prints days running, cycles, wakes, wakes per day, and how
many wakes a fixed-interval cron would have made over the same days.

Optional: point --transcripts at a Claude Code projects folder to price each
wake session from its token counts at Anthropic list prices. That figure is
an API-equivalent estimate, not money you were billed: on a Claude
subscription, headless wakes cost nothing extra.

Stdlib only. Prints aggregates; no message text leaves this module.
"""
from __future__ import annotations

import glob
import json
import os
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# $ per million tokens: (input, output, cache_read). Cache writes: 1.25 x
# input (5-minute) or 2 x input (1-hour), read from the usage block's split.
# Anthropic list prices as of 2026-11; edit here if they change.
PRICES = {
    "claude-opus-5-6": (4.00, 20.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-fable-5-1": (10.00, 50.00, 1.00),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
CACHE_WRITE_MULT = 1.25
CACHE_WRITE_1H_MULT = 2.0
WAKE_PROMPT = "Read the briefing at"


def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def read_events(paths: Iterable[Path]) -> List[Tuple[datetime, str, Dict[str, Any]]]:
    seen = set()
    events = []
    for p in paths:
        try:
            fh = open(p, encoding="utf-8")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ts, kind = e.get("ts"), e.get("kind")
                if not ts or not kind or (ts, kind) in seen:
                    continue
                seen.add((ts, kind))
                try:
                    events.append((_parse_ts(ts), kind, e))
                except ValueError:
                    continue
    events.sort(key=lambda x: x[0])
    return events


def summarize(events, cron_minutes: int = 30) -> Optional[Dict[str, Any]]:
    """The numbers, or None when the journal holds no cycles yet."""
    cycle_days = {t.date() for t, k, _ in events if k == "cycle"}
    if not cycle_days:
        return None
    kinds = Counter(k for _, k, _ in events)
    wakes = [(t, e) for t, k, e in events if k == "harness_invocation" and not e.get("dry_run")]
    ok = [t for t, e in wakes if e.get("ok")]
    per_day = Counter(t.date() for t in ok)
    days = len(cycle_days)
    cron = (24 * 60 / cron_minutes) * days
    return {
        "first": events[0][0].isoformat(),
        "last": events[-1][0].isoformat(),
        "days_running": days,
        "cycles": kinds["cycle"],
        "wakes_ok": len(ok),
        "wakes_failed": len(wakes) - len(ok),
        "held_by_floor": kinds["wake_filtered"],
        "wakes_per_day": round(len(ok) / days, 2),
        "days_with_zero_wakes": sum(1 for d in cycle_days if per_day.get(d, 0) == 0),
        "cron_minutes": cron_minutes,
        "cron_wakes": round(cron),
        "ratio": round(len(ok) / cron, 4) if cron else None,
    }


def _session_cost(path: str) -> float:
    by_id: Dict[Any, Tuple[str, Dict[str, Any]]] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if '"usage"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            m = e.get("message") or {}
            if m.get("usage") and m.get("model") in PRICES:
                by_id[m.get("id") or id(e)] = (m["model"], m["usage"])
    total = 0.0
    for model, u in by_id.values():
        pin, pout, pread = PRICES[model]
        cw = u.get("cache_creation_input_tokens", 0) or 0
        cw1h = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0) or 0
        total += ((u.get("input_tokens", 0) or 0) * pin
                  + (cw - cw1h) * pin * CACHE_WRITE_MULT + cw1h * pin * CACHE_WRITE_1H_MULT
                  + (u.get("cache_read_input_tokens", 0) or 0) * pread
                  + (u.get("output_tokens", 0) or 0) * pout) / 1e6
    return total


def _first_prompt(path: str) -> Tuple[str, Optional[str]]:
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") != "user":
                continue
            c = (e.get("message") or {}).get("content")
            txt = c if isinstance(c, str) else " ".join(
                b.get("text", "") for b in (c or []) if isinstance(b, dict))
            return txt.strip(), e.get("timestamp")
    return "", None


def price_wakes(folder: str, first: datetime, last: datetime) -> List[float]:
    """API-equivalent $ per wake session (subagents included) inside [first, last]."""
    costs = []
    for f in glob.glob(os.path.join(folder, "*.jsonl")):
        txt, ts = _first_prompt(f)
        if not txt.startswith(WAKE_PROMPT) or not ts:
            continue
        t = _parse_ts(ts)
        if not first <= t <= last:
            continue
        cost = _session_cost(f)
        sid = os.path.splitext(os.path.basename(f))[0]
        for sub in glob.glob(os.path.join(folder, sid, "subagents", "*.jsonl")):
            cost += _session_cost(sub)
        costs.append(cost)
    return costs


def add_costs(s: Dict[str, Any], costs: List[float]) -> Dict[str, Any]:
    if not costs:
        return s
    mean = statistics.mean(costs)
    p10 = sorted(costs)[len(costs) // 10]
    s.update({
        "cost_basis": "API-equivalent at list price, not money billed",
        "wake_sessions_priced": len(costs),
        "cost_per_wake_mean": round(mean, 2),
        "cost_per_wake_p10": round(p10, 2),
        "zugamind_total": round(mean * s["wakes_ok"], 2),
        "cron_total_at_p10": round(p10 * s["cron_wakes"], 2),
    })
    return s


def format_summary(s: Dict[str, Any]) -> str:
    one_in = f"1 in {round(1 / s['ratio'])}" if s.get("ratio") else "n/a"
    lines = [
        f"Since {s['first'][:10]} ({s['days_running']} days running):",
        f"  ZugaMind woke your agent {s['wakes_ok']} times "
        f"({s['wakes_per_day']}/day; {s['days_with_zero_wakes']} days with none).",
        f"  A {s['cron_minutes']}-minute cron would have woken it {s['cron_wakes']:,} times.",
        f"  That is {one_in}.",
        f"  {s['cycles']:,} attention cycles; {s['held_by_floor']:,} winners held below the floor; "
        f"{s['wakes_failed']} wakes failed.",
    ]
    if "cost_per_wake_mean" in s:
        lines += [
            f"  API-equivalent: ${s['cost_per_wake_mean']:.2f}/wake mean, ${s['cost_per_wake_p10']:.2f} cheapest tenth "
            f"({s['wake_sessions_priced']} sessions priced).",
            f"  ZugaMind ~${s['zugamind_total']:,.0f} vs cron ~${s['cron_total_at_p10']:,.0f} "
            f"(cron priced at the cheapest tenth). Not money billed on a subscription.",
        ]
    return "\n".join(lines)


__all__ = ["read_events", "summarize", "price_wakes", "add_costs", "format_summary", "PRICES"]
