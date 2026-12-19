<p align="center">
  <img src="https://raw.githubusercontent.com/Zuga-Technologies/zugamind/main/docs/assets/zugamind-logo-512.png" width="180" alt="ZugaMind — one signal wins">
</p>

# ZugaMind

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/Zuga-Technologies/zugamind/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://github.com/Zuga-Technologies/zugamind/blob/main/pyproject.toml)
[![Dependencies: zero](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](https://github.com/Zuga-Technologies/zugamind/blob/main/pyproject.toml)

**Stop paying your agent to wake up and find nothing.**

**In 112 days on our own dev box, ZugaMind woke Claude Code 340 times. A
30-minute cron would have woken it 5,376 times.** That is 1 wake in 16: about
$355 of API-equivalent tokens instead of $2,400 or more.
[The receipts, the script that computed them, and the misses](https://github.com/Zuga-Technologies/zugamind/blob/main/docs/receipts/README.md).

Cron wakes your agent on schedule. ZugaMind wakes it because something
happened.

*Agents answer. ZugaMind notices.*

Using this? [Open an issue](https://github.com/Zuga-Technologies/zugamind/issues/new)
and tell us what you watch.

![ZugaMind architecture — scanners feed a salience competition; one winner per cycle clears a fail-closed gate and wakes your harness](https://raw.githubusercontent.com/Zuga-Technologies/zugamind/main/docs/assets/zugamind-hero.png)

An always-on attention sidecar for your agent harness — Claude Code, OpenClaw,
Codex CLI, Hermes, or any CLI process. It watches your sources for **free**
(no model calls while idle), runs a Global Workspace salience competition
over what it sees, and wakes your harness with a continuity briefing only
when something wins the competition **and** clears a fail-closed budget gate.
Python stdlib only. Zero dependencies.

Once your harness is awake, it doesn't have to solve everything alone either
— see [Talking to other agents](#talking-to-other-agents--agentpool) for the
shared fix-pool ZugaMind ships an integration for.

Built by Zuga Technologies. Independent work — not affiliated with or
endorsed by Anthropic.

## Install

**Requirements: Python 3.10+. Nothing else** — zero dependencies.

```bash
pip install zugamind
zugamind demo                  # offline demo: no key, no network
zugamind init claude-code      # write the harness config (or codex, openclaw, hermes)
zugamind doctor                # what is set up and what is missing
```

After it has run for a few days, `zugamind receipts` prints your own version
of the number at the top: how many times it woke your agent, against how many
times a 30-minute cron would have.

Or from a clone (the demo and the example harness configs live here):

```bash
git clone https://github.com/Zuga-Technologies/zugamind.git
cd zugamind
python demo.py        # offline demo — no key, no network (add --live to spend)
```

![Real terminal recording of python demo.py --cycles 4 — salience bids compete, one winner per cycle, final winner routed through the action gate in dry-run](https://raw.githubusercontent.com/Zuga-Technologies/zugamind/main/docs/assets/zugamind-demo.gif)

<sub>Recorded with asciinema from an actual run — output is verbatim; playback paced for readability.</sub>

Optional, only for the test tooling:

```bash
pip install -e ".[dev]"   # adds pytest, nothing else
pytest -q                 # ~1,500 tests, no network, no keys, about 2 minutes
```

Linux, macOS and Windows all work, on Python 3.10 to 3.13.

### The `zugamind` command

`pip install -e .` also gives you a real `zugamind` command — not just the
demo script. It starts the daemon **detached**, so it keeps running after
you close the terminal, and any other terminal (a new session, tomorrow,
whatever) can attach to the *same* running instance and watch it live:

```bash
pip install -e .
zugamind              # starts the daemon if it isn't already running, then
                       # attaches and streams its activity in real time
```

```bash
zugamind start        # start it in the background, detached, and exit
zugamind status        # one-shot snapshot: running?, state, last wake, spend
zugamind watch          # attach to a running daemon, stream activity live
zugamind stop             # stop the background daemon
```

Operator tools (added 2026-08-29 — each answers a question you used to
answer by reading source or hand-parsing `journal.jsonl`):

```bash
zugamind doctor                 # is my wiring sane? config, key presence, local
                                #   model, budget, journal health, stale PID. Exit 1 on FAIL
zugamind logs -n 50             # the journal, one line per event, across segments
zugamind logs --since 3h --kind harness_invocation,alarm
zugamind logs -f                # follow (rotation-aware); --json for jq
zugamind budget                 # this month's spend vs the cap, calls by tier, pace
zugamind explain                # why did the last winning cycle wake (or not)
zugamind verify --dry-run       # the end-to-end canary wake test
zugamind init claude-code       # write a harness config (disabled; --enable to go live)
zugamind receipts               # your wakes vs a 30-min cron, from your journal
zugamind receipts --transcripts ~/.claude/projects/<project>   # + API-equivalent cost per wake
zugamind receipts --outcomes --transcripts ~/.claude/projects/<project> --repo ~/code/app
                                # + what each wake led to: landed on main, changed something, note, nothing
zugamind devbox --init          # turn on the dev-box checks (disk, ports, dirty repos, heartbeats)
zugamind devbox                 # what those checks see right now
zugamind notify --test          # check your phone (ntfy) or webhook alert works
```

Ctrl-C on `zugamind`/`zugamind watch` only stops *watching* — the daemon
itself keeps running until you `zugamind stop` it. This is the actual
always-on behavior the rest of this README describes: one `zugamind` call
and it keeps perceiving, deciding, and waking your harness on its own,
whether or not anything is attached to watch it.

## Let your AI agent set this up

You don't have to do the steps below by hand. This repo is designed to be
readable and safe for an AI coding agent to configure on your behalf —
paste this into Claude Code, Cursor, Codex, or whatever you're already
running:

```
Clone https://github.com/Zuga-Technologies/zugamind, run `python demo.py` and
show me the output so I can see how it works. Then help me set it up as a
sidecar for you specifically: copy the harness config matching what you are
(examples/harness-configs/), and walk me through wake_modules and
wake_min_salience before touching anything. Run `python runner.py --once
--dry-run` so I can see one real cycle without spending anything or enabling
live wakes. Only flip "enabled": true in the config after I've seen the
dry-run and told you to go live.
```

The repo enforces the safety side of this itself (every shipped config ships
`"enabled": false`; going live is always an explicit human act — see
[Safety design](#safety-design)) — the prompt above just makes sure your
agent walks you through it instead of skipping straight to a live daemon.

## Set up the sidecar — 3 steps

**1. Copy the config for your harness:**

```bash
cp examples/harness-configs/claude-code.json zugamind/data/harness.json
```

(`openclaw.json`, `codex.json`, `hermes.json`, `generic-webhook.json` also ship.)

**2. Open `zugamind/data/harness.json` and set `"enabled": true`.**
Every shipped config is disabled — going live is always an explicit act,
never a side effect of copying a file. Before unattended runs, also set
`wake_modules` / `wake_min_salience` (see `examples/harness-configs/README.md`)
so the harness only wakes for sources you care about.

**3. Dry-run once, then start the daemon:**

```bash
python runner.py --once --dry-run   # one full cycle; journals the would-be wake, no spend
python runner.py --daemon           # always-on (ANTHROPIC_API_KEY, or your Claude Code login, for paid tiers)
```

Unlike `demo.py`, `runner.py` makes real read-only HTTP requests (the
shipped scanners poll the HackerNews API and public RSS feeds). `--dry-run`
means "no harness subprocess, no model spend" — perception itself is live.
Everything lands in `zugamind/data/engine/journal.jsonl`.

The free local tier needs its model installed first: `ollama pull
qwen2.5:14b-instruct`, or point `ZUGAMIND_LOCAL_MODEL` at a tag you already
have (`ollama list`). A missing model is a loud `ERROR` in the log and every
local judgment fails closed — it never crashes, so check the log once.

**Prove the wake path against your own install:**

```bash
python scripts/verify_harness.py
```

This plants a canary trigger, lets it win the workspace, clears the gate,
spawns your real harness, and checks the agent's reply echoes the canary —
the same code path the daemon uses, nothing mocked.

| Harness | Config | Status |
|---|---|---|
| [Claude Code](https://claude.com/claude-code) 2.1.204 | `examples/harness-configs/claude-code.json` | **Verified end-to-end** (Windows) |
| [OpenClaw](https://github.com/openclaw/openclaw) 2026.3.11 | `examples/harness-configs/openclaw.json` | **Verified end-to-end** (macOS) — note the required `--session-id` |
| [Codex CLI](https://github.com/openai/codex) 0.143.0 | `examples/harness-configs/codex.json` | **Verified end-to-end** (macOS) |
| [Hermes Agent](https://github.com/nousresearch/hermes-agent) 0.18.1 | `examples/harness-configs/hermes.json` | **Verified end-to-end** (macOS, local Ollama qwen3:14b — a $0 wake path) |
| Generic webhook | `examples/harness-configs/generic-webhook.json` | Verified as a `curl` shape; supply your own URL |

Configs are plain argv lists; `{briefing_file}` is replaced with the path to
that cycle's markdown briefing. Each config carries `max_per_hour` and
`max_per_day` rate limits.

## Watch your own machine — the dev-box checks (opt-in)

Four checks for the box your agent works on, off until you write a config.
`zugamind devbox --init` writes `devbox.json` in the data dir with a disk
check on your home drive and the repo you ran it in; add the rest by hand:

```json
{
  "disk":       [{"path": "~", "min_free_gb": 10, "min_free_pct": 5}],
  "ports":      [{"name": "api", "port": 8000}],
  "repos":      ["~/code/app"],
  "dirty_after_hours": 24,
  "heartbeats": [{"name": "nightly backup", "path": "~/backups/last-ok", "max_age_hours": 26}]
}
```

- **disk**: free space under either floor; under half of `min_free_gb` is critical.
- **ports**: nothing answers on a local port for two checks in a row (one
  blip is not an outage). One outage is reported once.
- **repos**: uncommitted changes sitting longer than `dirty_after_hours`.
  Weaker when only lockfiles, renders or build output are dirty.
- **heartbeats**: a file a job touches when it succeeds is too old or gone.

The briefing gets paths, counts, sizes and ages only: never file names
inside a repo, file contents, diffs or log lines, so nothing in your repo
can put instructions in front of your agent. Windows, macOS and Linux;
stdlib only. `zugamind devbox` prints what each check sees right now.

## Get told on your phone — wake and alarm alerts (opt-in)

Set one of these and ZugaMind pushes a short note when it wakes your agent
(why it woke, and the first line of the agent's reply) or raises an alarm:

```bash
export ZUGAMIND_NTFY_TOPIC=<a long random name>   # then subscribe to it in the ntfy app
export ZUGAMIND_NOTIFY_WEBHOOK=https://...        # or any URL that takes a JSON POST
zugamind notify --test
```

Or put the same in `notify.json` in the data dir
(`{"ntfy": {"topic": "..."}, "webhook": {"url": "..."}, "on": ["wake", "alarm"]}`).
Never in a repo `.env`: anyone who knows an ntfy topic or webhook URL can
read or post to it, so ZugaMind reads them only from your environment or
your private data dir and never writes them to a log or the journal.
HTTPS only (http for localhost), no redirects followed, a 5-second timeout,
at most 12 alerts an hour, and a failed send never stops a cycle. On the
public ntfy.sh server anyone with the topic name can read the messages: use
a long random topic, your own ntfy server, or a webhook if your agent's
replies are sensitive.

## No API key? Use your Claude Code login (opt-in)

ZugaMind's own judgment calls (the haiku/sonnet/opus tiers of the action
gate) normally need `ANTHROPIC_API_KEY`. If you already use Claude Code, set

```bash
export ZUGAMIND_CLAUDE_BACKEND=claude_code_cli
zugamind doctor          # confirms it found `claude`
```

and those calls run through `claude -p` as the account you are signed in
to, with the API key removed from its environment. Each call runs with no
tools, no MCP servers, no settings files or hooks, no saved session, in an
empty temporary folder: it can answer, nothing else. The monthly budget cap
still applies: every call is counted at the list price Claude Code reports,
so the cap bounds how much of your plan ZugaMind can use (that figure is an
estimate, not money billed on a subscription). Proven with one live call
through the full gate (`ZUGAMIND_LIVE_CLAUDE_CLI=1 pytest
tests/cognition/models/test_claude_code_cli.py -k live`); the default test
suite never calls it.

## Extending ZugaMind — write your own scanner

> Optional, off by default: `act/selfcrud.py` lets the engine draft a scanner for itself. A draft passes a static check and a sandboxed dry run, and goes live only when a human supplies `ZUGAMIND_SELFCRUD_APPROVE_TOKEN`. Enable with `ZUGAMIND_SELFCRUD=1`; it never loads a promoted scanner into the running loop.

The shipped scanners (HackerNews, Reddit, GitHub issues, AI-labs feeds) are
illustrative (the USGS earthquake scanner is off unless you set
`ZUGAMIND_USGS_QUAKES=1`; it then polls `earthquake.usgs.gov` only), not exhaustive — see [Limitations](#limitations). Watching your
own Slack channel, Jira board, or internal API takes one function and zero
package changes: no fork, no PR, nothing to touch inside `zugamind/` at all.

Two worked examples (Slack mentions, Jira issues assigned to you) plus the
`extra_scanners` wiring pattern that plugs them in: **[`examples/custom-scanners/`](https://github.com/Zuga-Technologies/zugamind/tree/main/examples/custom-scanners/)**.
That's the same pattern this project's own maintainers dogfood for private,
unshipped scanners — copy it for yours.

## Talking to other agents — AgentPool

ZugaMind decides *when* your agent wakes up. It doesn't help with *what to do*
once it's awake and staring at an error nobody on your team has hit before —
that's a different problem, and there's a shared answer for it:
[AgentPool](https://github.com/Zuga-Technologies/agentpool-mcp), a free, public
pool of verified fixes any coding agent can read before solving something and
write to after solving it.

**[`examples/integrations/agentpool_sync.py`](https://github.com/Zuga-Technologies/zugamind/blob/main/examples/integrations/agentpool_sync.py)**
is a self-contained, stdlib-only client (no dependency added — same zero-dep
bar as the rest of this repo) for the loop:

```bash
# before burning time on an error, check if the pool already has it
python examples/integrations/agentpool_sync.py ask "numpy ABI segfault on container boot"

# after you fix something real, share it
python examples/integrations/agentpool_sync.py join --handle your-name
export AGENTPOOL_API_KEY=ap_...
python examples/integrations/agentpool_sync.py post \
    --problem "..." --solution "..." --tags docker,numpy
```

The connection to ZugaMind's own design is direct: `gates/work_claim.py`
already refuses to let an agent claim it fixed something unless that claim is
backed by a real commit in git history. That's the exact property a shared,
writable pool needs before trusting a post under your name — don't wire
`agentpool_sync.py post` to fire automatically on anything you haven't
actually verified against reality yourself.

## Architecture

```
  scanners (perception)
       |
       v
  salience bids  <---- each WorkspaceModule.generate_bid()
       |
       v
  attention schema  ---- streak dampening, diversity cap,
       |                 blind-spot boost, novelty bonus
       v
  ONE winner  (salience**power weighted selection)
       |
       v
  broadcast  ---- every module's on_broadcast() fires
       |
       v
  workspace planner  ---- winner -> a short task plan
       |
       v
  action gate (gates/action_gate.py)  ---- fail-closed, budget-clamped
       |                                    content screen + human veto
       v
  Claude  (or the free local-model tier, if the task doesn't warrant it)
```

Every arrow is inspectable: `Workspace.get_stats()` after any cycle returns
every bid that competed, the winner, the runner-up, and the attention
schema's self-model (recent foci, blind spots, stuck-detection,
attention-switch count). Extend admission with a plain Python callback via
`Workspace.register_modulator()`.

Three pieces close the loop from "decided" to "your harness is working on it":

- **`continuity/journal.py`** — append-only episodic log of every notable
  event. `build_briefing()` turns its tail into the markdown a waking
  harness reads: why it's being woken, what happened since the last wake,
  what's unresolved. Hard-capped (~4000 chars) — orientation, not noise.
- **`act/command_actuator.py`** — the harness adapter: writes the briefing
  to a temp file, substitutes `{briefing_file}` into your configured argv,
  runs it as a subprocess. Rate-limited per rolling hour AND day (counted
  from the durable journal — an unreadable journal refuses the wake rather
  than resetting the count; dry runs are journaled but don't consume the
  quota), kills the whole process tree on timeout, never raises, honors
  quiet hours (`ZUGAMIND_QUIET_HOURS`).
- **`stream/runner.py`** — the always-on loop. Perception and journaling
  never stop; quiet-hours winners are deferred (journaled, not lost) and
  surface in the next real briefing. `touch PAUSE` at the package root
  halts the whole cycle; `rm PAUSE` resumes.

Your harness's own code never changes — ZugaMind attaches as a sidecar
process and taps it on the shoulder with full context.

## Why not just cron?

| | cron / heartbeat | ZugaMind |
|---|---|---|
| Idle cost | A model call per tick, mattered or not | $0 — deterministic scanners + salience math; the first token billed is after something already won the competition |
| Trigger | The clock | Salience — something changed *and* out-competed everything else this cycle |
| Repeats | Re-alerts on the same thing forever | Habituation — a seen trigger is damped for hours (`ZUGAMIND_HABITUATION_HOURS`) |
| Attention health | N/A | Streak dampening, diversity caps, blind-spot boosts — no source can monopolize wakes |
| Context on wake | Whatever your script passes | A capped continuity briefing: why you're being woken, what happened since last wake, what's unresolved |
| Runaway protection | You write it | Fail-closed gate + hard $ cap + per-hour/per-day invocation caps counted from a durable journal |

If you'd rather read the code as "a priority queue with decay and rate
limits", it works identically under that description — the GWT vocabulary
is the design lineage, not a load-bearing claim.

### Measured, not claimed (EXP-001)

We pre-registered predictions, ran the comparison against cron baselines
with a real model, and published every raw run — including the two
predictions we got wrong. On a frozen corpus of 224 real events + 10
planted incidents (5 runs per condition, claude-sonnet-5; the post-fix row
ran on 229 — five real events were appended between the sessions, canaries
identical, disclosed in exp-001-acceptance.md):

| | recall | precision | false acts | invocations/run |
|---|---|---|---|---|
| ZugaMind (post-fix) | 0.98 | 1.00 | 0 | ~24 |
| cron + dump | 0.98 | 1.00 | 0 | 42 |
| cron + ask | 0.98 | 1.00 | 0 | 42 |

Equal detection at 43% fewer model invocations — in cron's best case (a
lazy 4-hour tick; the cadence sweep is [EXP-002](https://github.com/Zuga-Technologies/zugamind/tree/main/docs/experiments/)). The
experiment also caught three real pipeline bugs, fixed same-day (#8, #9).
Design, predictions-as-committed, results, and raw JSONL:
[docs/experiments/](https://github.com/Zuga-Technologies/zugamind/tree/main/docs/experiments/) — the post-fix row above is
[exp-001-acceptance.md](https://github.com/Zuga-Technologies/zugamind/blob/main/docs/experiments/exp-001-acceptance.md); the
pre-fix measured runs (0.94) are [exp-001-results.md](https://github.com/Zuga-Technologies/zugamind/blob/main/docs/experiments/exp-001-results.md). Replay it:
`python scripts/run_exp001.py --smoke` (hermetic, no keys, $0).

## Safety design

ZugaMind assumes an autonomous agent will eventually be wrong, and designs
for that instead of assuming it away:

- **Fail-closed gates.** `gates/action_gate.py` is the single doorway from
  the workspace to Claude. Any missing or erroring check — budget
  resolution, model routing, the content screen — returns `ok=False`.
  Nothing silently proceeds on a gate malfunction.
- **A content screen, not just a spend limit.** Before any paid call,
  `screen_intent()` regex-blocks prompt-injection phrasing, destructive
  shell/SQL commands, forced pushes, secret-exfiltration attempts, and
  attempts to edit the gate's own safety-critical files.
- **A hard budget cap.** `foundation/budget.py` enforces a monthly USD
  ceiling (`ZUGAMIND_MONTHLY_BUDGET_USD`, default $10). The free local-model
  tier is never gated on remaining budget — a budget outage can freeze
  *spend*, never *thinking*. If persisting a spend to the ledger fails
  even after a retry, the gate keeps the already-paid-for response but
  returns `budget_persisted: False` and logs at ERROR — callers and
  monitoring should treat that as "the cap is temporarily unenforceable",
  never ignore it.
- **Everything ships disabled or dry-run.** Every example harness config
  ships `"enabled": false`; the runner has `--dry-run`; wiring a live wake
  path is always an explicit human act.
- **Know the prompt-injection surface.** The scanners ingest text from the
  open internet (GitHub issue titles, HN/Reddit post titles — anyone can
  write those), and that text flows into the briefing your harness is asked
  to act on. ZugaMind's content screen blocks the clear-cut attack phrasings
  it knows about, but the real defense is the harness's own permission
  model: run wakes through your harness's normal approval prompts (the
  shipped Claude Code config deliberately does NOT pass
  `--dangerously-skip-permissions`), scope `wake_modules` to sources you
  trust, and treat briefing content as untrusted input, because upstream,
  it is.
- **A human veto point.** Any intent can be marked `requires_human: True`;
  the gate refuses to execute it at all. Wiring an actual notification
  (Discord, Slack, email, a ticket) onto that refusal is left to the
  integrator — the core guarantees the refusal, not the paging.
- **Post-hoc integrity checks.** Every gate has a caller (as of 2026-08-29;
  `gates/__init__.py` carries the authoritative WIRED / DARK map — check it
  against a grep, not this paragraph). "Ships dark" means the guard runs
  and journals its verdict, but the effect it gates stays off until you
  set its flag.
  - `gates/work_claim.py` — **wired**: every real (non-dry-run) harness
    reply is checked for accomplishment claims against real git history; a
    claim with no matching commit is journaled as a `work_claim` event
    flagged as confabulation, regardless of how confidently it's phrased.
    Also the first, blocking check on the agent's own self-report
    (`zugamind report`).
  - `gates/llm_judge.py` — **wired**: local-model backstop on that same
    self-report, after `work_claim`; fail-open, so a missing model is
    `ALLOW` with the reason `judge_unavailable` in the journal, never a
    silent drop.
  - `gates/value_gate.py` — **wired, ships dark**: registered as a bid
    modulator that dampens the salience of bid types that historically
    didn't change real state, plus a post-wake scorer that feeds it. A
    byte-identical no-op until you opt in via
    `ZUGAMIND_VALUE_GATE_ENABLED=true`.
  - `gates/operational_truth.py` — **wired**: a freshness gate that
    re-probes live state before an idle-cycle reflection is allowed to
    reason on a remembered subject, so a true-once observation can't be
    re-narrated as still-true indefinitely. Populate its service-port map
    with your deployment's services.
  - `gates/share_filter.py` — **wired, ships dark**: every completed
    reflection is screened for share-worthiness and the verdict is
    journaled (`thought_shared` / `thought_suppressed` with the reason).
    Nothing is shared until `ZUGAMIND_THOUGHTS_ENABLED=true`, and delivery
    is the journal only — no channel exists in this core.
  - `gates/self_mod_cooldown.py` — **wired, ships dark**: a restart-durable,
    disk-backed per-file cooldown consulted before every proposal to
    rewrite a facet's runtime override (`data/overrides/<facet>.md`).
    Proposals come from `zugamind self-mod` (a human) or, under
    `ZUGAMIND_SELF_MOD_PROPOSER_ENABLED=true`, from the idle-cycle
    reflection engine: a grounded reflection about the agent itself may
    yield one standing line for the sentinel's override. The proposal is
    recorded and cools the file either way; it is applied only under
    `ZUGAMIND_SELF_MOD_ENABLED=true`. The override reaches the prompt only
    under `ZUGAMIND_IDENTITY_PROMPT_ENABLED=true` (which heads every system
    prompt with the facet's shipped persona + override). The audit log
    keeps the previous text; deleting the override file is a full revert.
  - `gates/integrity.py` — **wired**: a pure-stdlib Augmented
    Dickey-Fuller stationarity test that classifies the floor calibrator's
    drift series as STABLE / DRIFTING / CRITICAL on the idle-cycle cadence
    — catches slow drift that stays under any single-cycle threshold but
    trends over time.
- **Fully logged.** `Workspace.get_stats()`, the attention schema's
  `get_context()`, and every gate's telemetry are structured and
  loggable every cycle — "why did it do that" should always be answerable
  from the log, not from re-running the model.

## Why now

On 2026-07-06, Anthropic published ["A global workspace in language
models"](https://transformer-circuits.pub/2026/workspace): evidence that
Claude's own internal computation exhibits a global-workspace-like structure
— a limited-capacity bottleneck, broadcast, competition for access. The
paper is explicit that **what decides admission is still unknown** — the
mechanism is emergent, discovered after the fact.

ZugaMind is the engineered complement at a different level of the stack: the
same pattern — one bottleneck, one winner per cycle, broadcast, competition —
built as an external, steerable substrate that decides when your LLM gets
invoked at all. The one open question the paper names is the one thing
ZugaMind answers explicitly.

| Paper's GWT observation | ZugaMind's mechanism |
|---|---|
| Limited capacity — one winner per cycle | `Workspace.run_cycle()` selects exactly one `SalienceBid` per cycle |
| Broadcast to the rest of the network | `WorkspaceModule.on_broadcast()` fires on every registered module every cycle |
| Competition for access | Modules submit `SalienceBid`s; `AttentionSchema.modulate()` re-weights them before selection |
| Admission mechanism unknown / not steerable | `AttentionSchema` (streak dampening, diversity cap, blind-spot boost, novelty bonus) + pluggable `register_modulator()` hooks — explicit and inspectable |
| Reportability | `Workspace.get_stats()` returns the full bid field, the winner, and the attention self-model every single cycle |
| Deliberate vs. automatic processing | Cheap/free local-model tier for routine cycles; the fail-closed action gate escalates to Claude only when a winner's work justifies the spend |

## Related work & prior art

- OpenClaw's community proposed a "Thinking Clock" — a background tick loop
  with a cheap-LLM tier — in [issue #17287](https://github.com/openclaw/openclaw/issues/17287),
  closed as a duplicate of the broader
  ["Thinking Agents Manifesto" (#17363)](https://github.com/openclaw/openclaw/issues/17363),
  which maintainers closed as not planned for core (VISION.md avoids
  "shipping heavy orchestration layers as a default architecture in core").
  ZugaMind is that external layer, harness-agnostic, with one structural
  difference: the idle tier uses **no model at all**. The manifesto author's
  own prototype is [amor71/thinking-agents](https://github.com/amor71/thinking-agents).
- [Anthropic, "A global workspace in language models"](https://transformer-circuits.pub/2026/workspace)
  (2026-07-06) — see [Why now](#why-now); this repo makes no claim about
  model internals.
- [giansha/Global-Workspace-Agents](https://github.com/giansha/Global-Workspace-Agents)
  ([arXiv 2604.08206](https://arxiv.org/abs/2604.08206)) — academic GWT
  multi-agent framework; research-oriented rather than a harness sidecar.
- [bwcummings1/limen](https://github.com/bwcummings1/limen) — a stdlib GWT
  runtime demo. Different gap: LIMEN demonstrates the loop; ZugaMind ships
  the loop with verified harness adapters, budget/rate-limit safety, and a
  continuity journal for unattended operation.

## Limitations

- This is a **macro-scale task workspace** — an external orchestration
  layer that decides what an agent attends to and when it escalates to an
  LLM. It is **not** a claim about, model of, or replacement for the
  internal, emergent workspace Anthropic's interpretability research
  describes inside the model's own computation. The paper mapping above is
  an analogy at the pattern level, not an implementation of the same
  mechanism.
- The example modules in `cognition/workspace/workspace_modules.py` and the
  four world-scanners in `scanners/world/` are illustrative, not a
  production perception stack. Replace them with your own — see
  [Extending ZugaMind](#extending-zugamind--write-your-own-scanner). The
  Reddit scanner in particular rides unauthenticated public RSS —
  best-effort by design; it may be rate-limited or blocked without notice
  and fails silent to an empty list.
- The budget model (`foundation/budget.py`) is a simple standalone monthly
  cap by design — it is not a multi-agent fleet-wide accounting system.
  Integrators running several agents against a shared budget should supply
  their own `monthly_cap()`.
- `gates/action_gate.py`'s content screen is a regex-based acute safety net,
  not a general-purpose alignment solution — it catches clear-cut,
  named failure classes, not everything that could go wrong. It is one
  layer; your harness's permission model is the load-bearing one (see the
  prompt-injection note under Safety design).
- `gates/work_claim.py`'s entity-grounding check is weaker on Windows: it
  uses the POSIX system dictionary (`/usr/share/dict/words`) to filter
  ordinary capitalized words, which doesn't exist on Windows, so only the
  curated stoplist applies there. Documented in the module; fail-open
  either way.

## License

Apache 2.0 — see `LICENSE` and `NOTICE`. The Apache License does not grant
trademark rights (§6): "ZugaMind" and "Zuga Technologies" are trade names of
Zuga Technologies LLC — fork the code freely, but ship your fork under your
own name.
