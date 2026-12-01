---
description: ADR-0296. A stacked branch records its parent boundary in git config key branch.<b>.iblBaseTip. bin/lib/branch-base.sh owns the key, every replay writer updates it, and readers stop when no proven tip exists.
last_verified: 2026-11-30
---

# ADR-0296: Recorded parent tip for stacked branches

**Status:** Accepted
**Date:** 2026-11-30
**Deciders:** backlog#2025 plan

## Context

`branch.<b>.iblBase` names the parent of a stacked branch. [backlog#2025](https://github.com/a-jay85/IBL5-backlog/issues/2025) showed that a name is not enough to find where the branch's own commits start. A local parent ref can be stale (route R1 and R2), a remote parent can be force-pushed (R3), and the harness and shell replay paths read the stale ref (R4). `bin/wt-new --existing` could also overwrite the recorded base (C1). Each case let a replay copy parent commits into the child as its own work.

This extends [ADR-0117](0117-stacked-pr-base-resolution.md), which records the base name.

## Decision

`branch.<b>.iblBaseTip` holds the boundary: the full SHA of the parent commit the branch's own work sits on. `bin/lib/branch-base.sh` owns it through `branch_base_tip_get`, `branch_base_replay_upstream` and `branch_base_record_onto`. A legacy `iblBase` that is itself a full 40-character SHA counts as the record. `bin/wt-new` writes the tip at fork. Every replay writer (`bin/postplan-fix`, `bin/wt-rebase`, and the post-plan harness in `tools/postplan-harness/harness/adapters/gitad.py`) calls `branch_base_record_onto` after it moves a branch. `bin/burndown-loop unblock-base-done` calls it after a hand replay. Readers stop without a proven tip and never fall back to a parent ref.

## Alternatives Considered

- Resolve the parent ref at replay time. Rejected because a local or remote parent ref can be stale or rewritten.
- Guess the boundary from the reflog or patch IDs. Rejected because a wrong guess replays parent commits without any error.
- Fall back to the merge-base when no tip exists. Rejected because after a squash merge the merge-base sits below every parent commit.

## Consequences

- Positive: the shell scripts and the harness apply one replay rule.
- Positive: a branch with no proven tip stops before any history change.
- Negative: after a hand rebase of a stacked branch, someone has to run `bin/burndown-loop unblock-base-done`.
- Negative: stacked branches created before this change, with a name in `iblBase`, need a one-time backfill with the same command.

## References

- `bin/lib/branch-base.sh`
- `bin/burndown-loop`
- `bin/wt-new`
- `bin/postplan-fix`
- `bin/wt-rebase`
- `tools/postplan-harness/harness/adapters/gitad.py`
- [ADR-0117](0117-stacked-pr-base-resolution.md)
