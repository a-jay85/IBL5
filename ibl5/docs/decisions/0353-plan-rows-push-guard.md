---
description: The pre-push hook refuses a push that breaks a plan mutation row, the harness maps that refusal to kind plan-rows, and the ci-fix seat may re-anchor only the rows the harness found NOT-APPLIED.
last_verified: 2026-12-14
---

# ADR-0353: Plan-row push guard and ci-fix re-anchor

**Status:** Accepted
**Date:** 2026-12-14

## Context

The Plan checks CI job runs each plan's `## Executable Mutations` rows against the PR head. In 17 of the 40 newest failed Plan checks runs, the cause was a row whose `match:` text no longer occurred exactly once in its file (NOT-APPLIED). A later commit had moved or reworded the code the row pins. PR #4795 made the plan file read-only for every write-capable harness seat, so the ci-fix seat could no longer repair such a row, and nothing stopped a push from breaking one ([backlog#2441](https://github.com/a-jay85/IBL5-backlog/issues/2441)).

## Decision

`bin/pre-push-adr-hook` runs `bin/lib/plan-exec-mutations match --rev HEAD --prev-rev <remote-tracking tip>` for a branch that has a plan. It refuses the push with `PLAN-ROWS-NOT-APPLIED:` only for a regression: a row that applied at the remote tip and no longer applies at HEAD. A first push and a row that was already NOT-APPLIED pass. The harness maps that refusal to error kind `plan-rows` (`harness/adapters/gitad.py`), which skips the gatefix seat. In the ci-fix loop, `harness/plan_guard.py` keeps one kind of plan edit under the ci-fix purpose: an edit to only the `match:` and `replace:` lines of rows the harness found NOT-APPLIED before the call. `harness/plan_reanchor.py` judges the edit with four tests, cheapest first: the plan masked by `pmd_mask_plan` is unchanged, the plan still parses, each changed row makes the same mutation as before, and each changed row re-proves alone (its check fails under the mutation). A refused edit is restored and held as `reanchor-refused`. A refused ci-fix push keeps its commit local and the loop goes on, so the next attempt re-anchors the rows it broke. This amends the PR #4795 read-only rule for the ci-fix purpose only.

## Alternatives Considered

- **Per-caller checks.** Patch each pusher to run the match. Rejected because: thread rescue and future seats would each need the patch, and every pusher already passes through the shared hook.
- **Refuse any NOT-APPLIED row.** Rejected because: it blocks automouse checkpoint pushes mid-implementation and needs a bypass flag every agent could set.
- **Judge inline in plan_guard.** Rejected because: plan_guard keeps one job (snapshot, restore, note), and a separate judge module is testable alone.
- **A language linter for the new replace.** Rejected because: `php -l` and friends cover a few languages and say nothing about whether the mutation changed meaning. Core equality alone was also rejected, because it refuses the edited-condition shape of PR #4789 row 8.
- **Retry inside the ci-fix call on refusal.** Rejected because: continuing the loop computes the next allowed set from the tree that holds the local commit, and the existing attempt cap and wall budget bound it with no new counter.

## Consequences

- Positive: a push can no longer silently break a plan row that applied at the remote tip.
- Positive: the ci-fix seat can repair a stale row without a human, under a judge it cannot widen.
- Negative: every push of a planned branch runs one `match` pass, and a ci-fix re-anchor costs one `run` per changed row.

## References

- `bin/lib/plan-exec-mutations` (`match` subcommand)
- `bin/pre-push-adr-hook`
- `tools/postplan-harness/harness/adapters/gitad.py`
- `tools/postplan-harness/harness/plan_guard.py`
- `tools/postplan-harness/harness/plan_reanchor.py`
- `tools/postplan-harness/harness/cifix.py`
- `tools/postplan-harness/runner.py`
- `bin/test-plan-exec-mutations`
