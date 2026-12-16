---
description: "A PR that changes behavior carries a proof comment made by a real run. Scripts pick the level. The hold ships report-only until a trial meets a counted bar."
last_verified: 2026-12-15
---

# ADR-0355: PR proof before READY

**Status:** Accepted
**Date:** 2026-12-15

## Context

PR #4642 reached the owner as ready to merge with no run that showed its main button worked. Its end-to-end tests only checked refusals. ADR-0351 left the proof to a plan line and a reviewer who reads it. Nothing ran the change. The owner asked that no PR be called ready, and that `bin/pr-burndown-gadget` suggest no merge, without clear proof.

## Decision

Post-plan Phase 5.1 runs each PR at a proof level and writes one proof comment. A script picks the level from the diff (`bin/lib/proof-levels.tsv` plus detectors in `tools/postplan-harness/harness/outcome_verdict.py`). No model picks it.

| Level | What runs |
|---|---|
| exempt or wording | Nothing. Docs, tests and comment-only edits land here. |
| test | The PR's own tests pass with the change, and at least one fails without it. |
| tool | The test rule, plus one real command per changed tool from `bin/lib/tool-dry-runs.tsv`. |
| live | A model session presses each changed control on the worktree's own site with real data. The harness counts the rows itself. |

A path that no rule knows counts as live. The detectors raise an app file to live when its diff touches form input, a database write, SQL, or a tick, sync, export or import path.

The comment holds typed fields only (`tools/postplan-harness/harness/proof_receipt.py`). It counts when the trusted author wrote it and its patch key matches the current behavior diff. A clean rebase keeps the key.

The live session gets two tools: Read and `bin/proof-run`. That script is the fence. It reaches one worktree stack, refuses to run when mail or Discord could leave the machine, and starts the browser in a container on a closed Docker network. `bin/test-proof-run` covers it.

Arming condition 22 in `tools/postplan-harness/harness/armable.py` and its shell twin in `bin/lib/pr-armable.sh` hold a PR without current proof. Both wait for `ENFORCE` in `proof_receipt.py`. The burndown table refuses a merge suggestion without proof from day one.

## Trial and flip decision

The trial ran on 13 merged PRs on 2026-12-15. It used test and tool runs only and started no live run. It posted nothing and pushed nothing.

Trial counts: survey pass=0 failed=1 could-not-run=6 live=0; tool pass=0 failed=6 could-not-run=0

The hold stays report-only. Not flipped: survey live runs are 0 and the bar is 3, and 6 of 7 survey runs could not run when the bar allows 20%.

- The six survey PRs that could not run carry tests from `ibl5/tests/DatabaseIntegration/`. Those tests need a database, and the proof copy of the PR has none.
- PR #4736 failed as `passes-without-change`. It deletes dead code, so no test can fail without it. Its plan would need the `refactor:` proof form.
- Five tool PRs failed as `needs-dry-run-row`. Their `bin/check-*` scripts merged before `bin/lib/tool-dry-runs.tsv` existed.
- PR #4769 failed as `needs-test-with-failing-side`, which the plan expected.

The level script agreed with the survey on all 22 PRs checked again: 9 live, 7 test and 6 tool.

One real snapshot took 78 seconds to load, so `SNAPSHOT_LOAD_BUDGET_SECS` stays at 420. With a mail config planted on a real stack, `bin/proof-run preflight` exited 3. With it gone, it exited 0.

Three things need an answer before the flip. Database tests need a database in the proof copy. The live level needs at least three real runs. A PR that is live only because of a path such as `bin/pr-cycle-tick` has no button to press, so it cannot pass a live proof today.

## Choices settled during the build

- The harness moves only stacks it started onto the closed network.
- Rows before a press come from the count `bin/proof-run` logged. No second copy of the database is kept.
- The CI fix budget of 4800 seconds counts from the start of the run, so it already pays for the proof stage.
- A stack the harness started earlier is stopped and loaded again, so each live run sees fresh data.

## Alternatives Considered

- Disarm every armed PR with no proof at flip time. Rejected because those PRs passed the rules in force when they were armed.
- Let a missing `**Proof:**` line hold the PR through the slim reviewer. Rejected because the proof stage already holds an untested PR. The reviewer reports it as a nit.
- Accept an end-to-end spec as the test proof. Rejected because refusal-only specs are the #4642 failure. The test runner's copy also has no browser or site.
- Let the live session report its own row counts. Rejected because a session can claim a count it never saw. The fence logs each count, and the harness runs the query again.
- Put the burndown refusal behind `ENFORCE` too. Rejected because a suggestion is advice, and refusing it takes no merge right from anyone.

## Consequences

- Positive: a PR cannot be called ready on green CI alone once `ENFORCE` is on.
- Positive: the proof comment says which steps could not run for real, from a closed list.
- Negative: a live proof takes one stack load and one model session per behavior PR.
- Negative: the harness moves a stack it started onto a network with no way out. Mail sends fail there, because the local mail catcher is on another network.

## References

- `bin/outcome-verdict`
- `bin/proof-run`
- `bin/test-proof-run`
- `bin/lib/proof-levels.tsv`
- `bin/lib/tool-dry-runs.tsv`
- `tools/postplan-harness/harness/proof_fence.py`
- `tools/postplan-harness/harness/proof_runner.py`
- `ibl5/docs/decisions/0351-retire-outcome-bot.md`
