---
description: bin/burndown-loop runs one fresh headless /burndown session per batch, paced so weekly utilization tracks a straight line to (100 - reserve)% at seven_day.resets_at.
last_verified: 2026-12-06
---

# ADR-0162: Unattended /burndown loop paced against the weekly window

**Status:** Accepted
**Date:** 2026-10-02

## Context

The owner re-ran /burndown by hand every few minutes. Each run pays about 20 turns of fixed
overhead, and runs stop at the 5-unit cap (`BD_BUDGET` in `bin/lib/burndown.sh`) while the
triage report holds hundreds of open, never-dispatched issues. Cache-read cost per turn
grows with session length (about 42k at 28 turns, 89k at 127 turns), so a bigger single
session costs more than several fresh 5-unit sessions. The binding limit is the weekly
window. Running into the 93% drain zone (ADR-0143) starves interactive work for the rest
of the week.

## Decision

`bin/burndown-loop` is a launchd-detached loop. Each iteration reads usage live and
computes allowed = (100 - R) * (168 - hours_left) / 168, where hours_left counts down to
`seven_day.resets_at` and R is `IBL5_BURNDOWN_RESERVE_PCT` (default 10). It starts a new
headless `claude -p` /burndown session only when weekly utilization is below allowed and
`usage_zone` is normal. Otherwise it sleeps for at most 30 minutes, logged, and re-reads. A
missing or failed reading fails closed (sleep), because the loop is discretionary work.
Drain or stop zones pause through `usage_prestart_gate` (exit 75, runner `burndown-loop`,
priority 4), and `bin/usage-gate-coordinator` resumes it through `--resume-paused`. The
outcome of a batch is read from new `burndown-batch-*.json` ledgers. A first-round
`LEDGER: none` writes no ledger, so the session prints a sentinel line for that case. The
loop ends on supply exhaustion, a fail-closed exit 3 from /burndown, a graceful `stop`, or
3 consecutive failed batches, and sends one Discord DM.

The pacing math is `usage_pace_verdict` in `bin/lib/usage-gate.sh`, a pure function
tested in `bin/test-usage-gate`. The loop is tested by `bin/test-burndown-loop`.

Meta-tooling bar: two new `bin/` scripts. `bin/plan-now` launches one session and owns its
dispatch and review flow. `bin/lib/burndown.sh` is a sourced selection library with no
process lifecycle. A long-lived paced loop with a lock, a launchd unit and gate resume is
a distinct trigger that neither hosts without straining its single job.

## Addendum — pacing, windows and loop exit (2026-12-02) <!-- slop-ok -->

Original figure: R defaulted to 10 all week, a batch started whenever utilization was under the line in the normal zone, the loop ended on supply exhaustion, and it had no open-PR cap. Today's figure: R is 0 in the last 24 hours, work starts in a 02:00 to 07:00 night window except in the 48-hour endgame or before an owner burn deadline (which also turns the drain and stop zones off), an empty backlog re-checks every 240 minutes and may scout (only `--once` ends as exhausted), and `IBL5_BURNDOWN_PR_CEILING` offers a cap that defaults to 0 (none). What changed: later loop changes added these controls, and the abort retry in the 2026-10-03 addendum now starts at 600s and doubles per consecutive abort.

## Alternatives Considered

- Loop inside one /burndown session, or raise `BD_BUDGET`. Rejected because cache-read cost per turn grows with session length, so one long session costs more than several fresh ones.
- Estimate a burn rate from two usage readings. Rejected because it needs persisted history and is noisy over short gaps. One live reading plus `resets_at` is stateless.

## Consequences

- Batches run back to back early in a window only when utilization is under the line,
  and the loop slows itself as it nears the line.
- The loop never yields to automouse and has no open-PR cap. Its dispatched children are
  gated on their own.
- Raising `BD_BUDGET` or looping inside one session stays rejected (cost per turn).

## Addendum: abort retry, backoff-aware sleep, self re-exec (2026-10-03)

The Decision said the loop ends on a fail-closed exit 3 from /burndown. Since this change, an exit-3 batch counts toward the same `IBL5_BURNDOWN_MAX_FAILS` cap as a failed batch, sleeps 600s, and retries. The loop ends `fail-closed` (rc 1) only when the cap is reached. The trigger was a one-off `gh pr list` failure on 2026-10-03 that left the loop dead for about 6 hours.

The Decision said a missing or failed reading fails closed with a sleep. That still holds, and only the length changed. A stale reading (fetch rc 2) sleeps out the 429 backoff plus 5s, clamped to 30-300s, or 120s without a backoff, where it used to sleep 1800s. No reading (rc 1) still sleeps 1800s. A stale reading never launches a batch.

The loop now re-execs itself between batches when `bin/burndown-loop`, `bin/lib/usage-gate.sh` or `bin/lib/usage-fetch.sh` changes on disk. It keeps the same PID, lock, SID and counters, so a long-running loop picks up landed fixes without a restart.

## Addendum: the loop ignores the owner burn deadline (2026-12-06)

The 2026-12-02 addendum said an owner burn deadline lets the loop launch outside the night window and turns the drain and stop zones off. The owner now uses the burn-deadline file to lift the usage gate for every other session while the loop keeps the weekly limits. `bin/burndown-loop` exports `IBL5_USAGE_BURN_DEADLINE_OFF=1`, and `usage_burn_deadline` returns nothing under it. The loop and its batch sessions keep the pace line, the night window, the endgame timing and the drain and stop zones, whether or not the file exists.
