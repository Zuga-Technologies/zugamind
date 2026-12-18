# Receipts: 112 days of ZugaMind waking a real agent

We run ZugaMind on our own Windows dev box, in front of Claude Code
(`claude -p`), watching our repos, our goal tree, a few infrastructure
checks and a handful of AI-lab news feeds. This page is what it actually did,
computed by a script from its own journal, not by eye.

**Headline: in 112 days ZugaMind woke Claude Code 340 times. A 30-minute
cron over the same days would have woken it 5,376 times. That is 1 wake for
every 16 a cron would make.**

## The numbers

Measured window: 2026-08-29 to 2026-12-18 (UTC). The deployment started on
2026-07-12; the journal before Aug 29 was rotated away, so those weeks are not
counted here.

| | |
|---|---|
| Days running | 112 |
| Attention cycles | 17,710 |
| Wakes fired | 361 (340 ok, 21 failed: timeouts or API errors) |
| Cycle winners held back by the salience floor | 17,269 |
| Wakes per day | 3.0 mean, 2.5 median, 10 max |
| Days with zero wakes | 39 of 112 |
| A 30-minute cron, same days | 5,376 wakes |
| **Ratio** | **0.063 (1 in 16)** |

### What a wake costs

Our wakes run on a flat Claude subscription (the launcher unsets
`ANTHROPIC_API_KEY`), so the **metered money we paid for wakes was $0**. That
makes the dollar comparison useless for anyone on the API, so the script also
prices every wake session at Anthropic list prices from the token counts in
its Claude Code session log (250 of the 257 wakes since Sep 27 have a log).
These are API-equivalent figures, not money we paid:

| | API-equivalent |
|---|---|
| Cost per wake | $1.04 mean, $0.85 median, $0.44 for the cheapest tenth |
| ZugaMind, 340 wakes | about **$355** |
| 30-minute cron at the mean wake cost | about $5,600 |
| 30-minute cron if every check were as cheap as our cheapest tenth | about **$2,400** |

The conservative cron line is the fair one: a cron check that finds nothing
is cheaper than a wake that investigates something real. Even priced that way
the cron costs about 6.7 times more. ZugaMind's own cycles cost nothing:
scanners are plain Python and the salience competition makes no model call.

Reproduce: [`wake_receipts.py`](wake_receipts.py) (stdlib only; every path is
an argument). Output of the run quoted here:
[`wake_receipts_output.txt`](wake_receipts_output.txt).

## What the wakes led to

Fewer wakes only matter if the wakes do something. `zugamind receipts
--outcomes` reads each wake's Claude Code session log, sees which tool calls
actually ran (a call a hook refused does not count), and checks every commit
against the repos you name. Of the 341 successful wakes, 249 still have a
session log (logs before late September were deleted by Claude Code's 30-day
cleanup):

| Outcome | Wakes | |
|---|---|---|
| A commit that reached main within 48h | 18 | 7% |
| Changed something else: filed a ticket, sent a message, edited a file, committed to a branch | 28 | 11% |
| Wrote a status note only (goal note, ticket note, status line) | 189 | 76% |
| No write at all | 14 | 6% |

**So 18% of graded wakes changed something, and 7% landed code.** We count a
commit that only touched a notes or status file as a note, not as work. Most
wakes (225 of 341) came from goals going stale; those usually end with the
agent checking where the goal stands and writing that down (16% changed
something). News wakes were rarer and changed something more often (31%), and
12 of the 18 landed commits were fixes to ZugaMind's own filters or launcher
after a wake that should not have happened.

That is the honest shape: ZugaMind is good at deciding *when* to look, and the
looking is cheap, but most looks end in a note. Run it on your own setup:

```
zugamind receipts --outcomes --transcripts ~/.claude/projects/<project> \
    --repo ~/code/app --repo ~/code/lib --note-pattern 'NOTES\.md$'
```

Without session logs it falls back to "any commit in the repo within 48h of
the wake", labelled as an estimate (it over-counts when other people commit).
Output of our run: [`wake_outcomes_output.txt`](wake_outcomes_output.txt).

## Three wakes that caught something real

1. **The always-on box was 99% full (Dec 5).** The infrastructure scanner
   fired with 4.4 GiB free on the machine that runs our background agent. The
   wake found a 3.3 GiB log from a service stuck in a restart loop and a
   duplicate startup job causing it, compressed the log, disabled the
   duplicate, and asked one yes/no about deleting old model checkpoints. Nine
   days later the disk had 234 GB free.
2. **A nightly pipeline had been failing silently for 54 days (Dec 10).** A
   goal went stale, ZugaMind woke the agent, and the agent found the cause: one
   half-written line out of 52,203 in a spend log crashed the paid steps every
   night since Oct 16. The nightly report kept printing the same row count
   and "$0.00", which reads like a quiet night, not a crash. Every published
   patch note after Oct 16 was missing.
3. **Finished work stranded in a dirty tree (Sep).** The dirty-repo scanner
   fired on a project with uncommitted changes. The wake read the diff, saw it
   was a finished fix (a missing auth startup call, plus a one-line import
   without which already-committed code raised `NameError`), verified both
   compiled, and committed them. The signal closed itself because the dirty
   tree no longer existed.

Another one worth naming: a vendor's rejection email blocking a store launch
sat unread for a day and a half; a goal-staleness wake found it and turned it
into one 10-minute task with dates attached.

## Honest misses

- **A nag that could never go quiet (July).** The priority-goals module kept
  "last touched" in memory, so every restart reset it to a 9999-hour sentinel.
  The same sentence won the attention cycle at least 8 times. Fixed by
  persisting the state.
- **News that changed nothing (Dec 5-12).** In one reviewed week, 6 of 20
  wakes were AI-lab news with no effect on our code and 4 repeated an earlier
  wake. Only 4 were clearly useful and 5 more were routine goal notes.
- **A stale snapshot woke a goal a day early (Dec 14).** Our goal-tree scanner
  quietly stopped refreshing on Dec 8 when the server stopped sending a field;
  for six days every goal was judged on old dates. The wake that fired early
  found and fixed the scanner.

Across the 57 wakes we graded by hand in our wake notes (mostly July to
September), 21 were worth it, 6 borderline and 30 were noise, repeats or false
alarms, most of it from tuning that later got fixed.
A 1-in-3 hit rate is not magic. The point is the denominator: 340 wakes to
read instead of 5,376.

*Using this? [Open an issue](https://github.com/Zuga-Technologies/zugamind/issues)
and tell us what you watch.*
