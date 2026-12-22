#!/usr/bin/env python3
"""Wake receipts: how often a real ZugaMind deployment woke its agent, versus a cron.

Reads (all paths are arguments, nothing is hard-coded):
  --journal   one or more ZugaMind engine journals (journal*.jsonl, any order)
  --transcripts  optional: a Claude Code projects folder (*.jsonl session logs);
                 wake sessions are the ones whose first prompt starts with
                 "Read the briefing at" (the prompt in harness.json)
  --cron-minutes  the cron interval to compare against (default 30)

Prints aggregate numbers only. No message text leaves this script.

Cost note: the deployment measured here runs `claude -p` on a flat Claude
subscription (the launcher unsets ANTHROPIC_API_KEY), so the metered money
spent on wakes is $0. To make the cron comparison meaningful for someone on
the API, each wake is ALSO priced at Anthropic list prices from the token
counts in its session log ("API-equivalent"). That figure is not money we paid.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone

# $ per million tokens: (input, output, cache_read). Cache writes = 1.25 x input
# (5-minute) or 2 x input (1-hour), read from the usage block's split.
# Source: Anthropic API price table as of 2026-11 (claude-api skill cache).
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


def parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def read_journals(paths):
    seen = set()
    events = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ts = e.get("ts")
                kind = e.get("kind")
                if not ts or not kind:
                    continue
                key = (ts, kind)
                if key in seen:  # rotated files can overlap
                    continue
                seen.add(key)
                events.append((parse_ts(ts), kind, e))
    events.sort(key=lambda x: x[0])
    return events


def session_cost(path):
    """API-equivalent $ for one session file, deduplicating by message id."""
    by_id = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if '"usage"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            m = e.get("message") or {}
            u = m.get("usage")
            model = m.get("model")
            if not u or not model or model.startswith("<"):
                continue
            by_id[m.get("id") or id(e)] = (model, u)
    total = 0.0
    unpriced = 0
    for model, u in by_id.values():
        price = PRICES.get(model)
        if not price:
            unpriced += 1
            continue
        pin, pout, pread = price
        cw = u.get("cache_creation_input_tokens", 0)
        cw1h = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0)
        total += (
            u.get("input_tokens", 0) * pin
            + (cw - cw1h) * pin * CACHE_WRITE_MULT
            + cw1h * pin * CACHE_WRITE_1H_MULT
            + u.get("cache_read_input_tokens", 0) * pread
            + u.get("output_tokens", 0) * pout
        ) / 1e6
    return total, unpriced


def first_prompt(path):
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


def wake_costs(folder):
    out = []
    unpriced = 0
    for f in glob.glob(os.path.join(folder, "*.jsonl")):
        txt, ts = first_prompt(f)
        if not txt.startswith(WAKE_PROMPT) or not ts:
            continue
        cost, up = session_cost(f)
        unpriced += up
        # subagents a wake session spawned are billed to that wake
        sid = os.path.splitext(os.path.basename(f))[0]
        for sub in glob.glob(os.path.join(folder, sid, "subagents", "*.jsonl")):
            c2, up2 = session_cost(sub)
            cost += c2
            unpriced += up2
        out.append((parse_ts(ts), cost))
    out.sort()
    return out, unpriced


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", nargs="+", required=True)
    ap.add_argument("--transcripts")
    ap.add_argument("--cron-minutes", type=int, default=30)
    a = ap.parse_args()

    ev = read_journals(a.journal)
    kinds = Counter(k for _, k, _ in ev)
    first, last = ev[0][0], ev[-1][0]
    span_days = (last - first).total_seconds() / 86400
    cycle_days = {t.date() for t, k, _ in ev if k == "cycle"}
    wakes = [(t, e) for t, k, e in ev if k == "harness_invocation" and not e.get("dry_run")]
    wakes_ok = [t for t, e in wakes if e.get("ok")]
    per_day = Counter(t.date() for t in wakes_ok)
    days_running = len(cycle_days)
    cron_per_day = 24 * 60 / a.cron_minutes
    cron_wakes = cron_per_day * days_running

    print(f"window_utc            {first:%Y-%m-%d %H:%M} -> {last:%Y-%m-%d %H:%M}")
    print(f"calendar_days         {span_days:.1f}")
    print(f"days_running          {days_running}   (days with at least one cycle)")
    print(f"cycles                {kinds['cycle']}")
    print(f"wakes_fired           {len(wakes)}   (ok={len(wakes_ok)}, failed={len(wakes) - len(wakes_ok)})")
    print(f"wake_candidates_held  {kinds['wake_filtered']}   (cycle winner below the salience floor)")
    print(f"rate_limited          {kinds['harness_rate_limited']}")
    print(f"harness_skipped       {kinds['harness_skip']}")
    print(f"wakes_per_day_mean    {len(wakes_ok) / days_running:.2f}")
    print(f"wakes_per_day_median  {statistics.median([per_day.get(d, 0) for d in cycle_days]):.1f}")
    print(f"wakes_per_day_max     {max(per_day.values()) if per_day else 0}")
    print(f"days_with_zero_wakes  {sum(1 for d in cycle_days if per_day.get(d, 0) == 0)}")
    print(f"cron_{a.cron_minutes}min_wakes       {cron_wakes:.0f}   ({cron_per_day:.0f}/day x {days_running} days)")
    ratio = len(wakes_ok) / cron_wakes
    print(f"ratio_vs_cron         {ratio:.3f}   (ZugaMind wakes / cron wakes; 1 in {1 / ratio:.0f})")

    if a.transcripts:
        costs, unpriced = wake_costs(a.transcripts)
        cs = [c for t, c in costs if first <= t <= last]
        if costs:
            same = sum(1 for t in wakes_ok if t >= costs[0][0])
            print()
            print(f"coverage              {len(cs)} wake session logs vs {same} ok wakes in the journal over the same dates")
        if cs:
            mean = statistics.mean(cs)
            med = statistics.median(cs)
            p10 = sorted(cs)[len(cs) // 10]
            print()
            print("cost_basis            API-equivalent at list price (metered money paid: $0, flat subscription)")
            print(f"wake_sessions_priced  {len(cs)}   ({costs[0][0]:%Y-%m-%d} -> {costs[-1][0]:%Y-%m-%d}; unpriced msgs={unpriced})")
            print(f"cost_per_wake_mean    ${mean:.2f}")
            print(f"cost_per_wake_median  ${med:.2f}")
            print(f"cost_per_wake_p10     ${p10:.2f}   (cheapest tenth: closest to a cron check that finds nothing)")
            print(f"zugamind_total_equiv  ${mean * len(wakes_ok):,.0f}   ({len(wakes_ok)} wakes x mean)")
            print(f"cron_total_at_mean    ${mean * cron_wakes:,.0f}")
            print(f"cron_total_at_p10     ${p10 * cron_wakes:,.0f}   (conservative: every cron check as cheap as our cheapest wakes)")


if __name__ == "__main__":
    main()
