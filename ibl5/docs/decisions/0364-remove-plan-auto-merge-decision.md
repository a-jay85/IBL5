---
description: Plans carry no merge verdict. The auto_merge and hold_trigger keys and the hold-justification section are retired, and arming condition number 7 is never reused.
last_verified: 2026-12-23
---

# ADR-0364: Remove the plan-level auto-merge decision

**Status:** Accepted
**Date:** 2026-12-21

## Context

[ADR-0323](0323-ci-decides-merges.md) made the plan's `auto_merge:` flag advisory. After that, the refire waiter was the last place the flag blocked anything. Planners still spent effort setting the flag, writing an `## Automouse Hold Justification` section and reviewing both. The section kept producing claims that the owner would sign off on a PR when no check asked for that.

## Decision

This section describes the end state of five slices. The Rollout section says which slice makes each part true.

A plan carries no merge verdict. A plan that moves a golden baseline declares it with a line-1 `golden_change: <reason>` key, and `bin/check-plan` requires a reason of 15 or more characters. Old `auto_merge:` and `hold_trigger:` keys and old hold sections are ignored. One legacy reader in `tools/postplan-harness/harness/planfile.py` still turns an old golden token into the PR body's `Golden-change:` line. Arming condition number 7 is retired and never reused, and `tools/postplan-harness/harness/holdrepeat.py` drops 7 from stored hold records. Gate `[H]` and the `[OC]` coupling are gone from `bin/check-plan`. The refire waiter reads no plan. `tools/postplan-harness/tests/test_plan_merge_flag_retired.py` fails when a tracked file outside its allowlist names the retired flag.

## Rollout

Each slice is its own PR, split from #4983. A slice's part holds only once that slice merges.

| Slice | Branch | What it makes true |
|---|---|---|
| 1 | `plan-merge-flag-arming` (#5015) | Arming reads no plan flag and condition number 7 is retired. The harness reads `golden_change:` and skips a reason under 10 characters. The legacy golden reader exists. |
| 2 | `plan-merge-flag-scripts` | `bin/check-plan` loses gate `[H]` and the `[OC]` coupling and gains the 15-character `golden_change:` rule. The refire waiter stops reading the plan. |
| 3 | `plan-merge-flag-docfix` | The docfix scripts seed and split plans without the merge keys. |
| 4 | `plan-merge-flag-planner` | The `/plan` skill stops asking for a merge verdict. |
| 5 | `plan-merge-flag-sweep` | `holdrepeat.py` skips a stored 7, and the scan test for the retired flag lands. |

Until slice 2 merges, `bin/check-plan` still requires `hold_trigger:` and a hold section on a plan with `auto_merge: false`, and `bin/pr-refire-after-job` still leaves such a plan to the owner.

### Rollout addendum 2026-12-22

`plan-merge-flag-planner` merges before `plan-merge-flag-scripts`, because the two together were over the slim reviewer's 250,000-byte limit. The `bin/check-plan` part of slice 2 (gate `[H]`, the `[OC]` coupling and the `golden_change:` rule) ships with the `/plan` skill in slice 4. Slice 2 keeps the refire waiter, the harness cleanup and the queue displays.

## Alternatives Considered

- **Keep the flag as a record only.** Rejected because the record kept producing false "owner signs off" claims, as in backlog#2454.
- **Bulk-edit old plans to drop the keys.** Rejected because old plans are history, and about 830 files would change.

## Consequences

- Positive: merges depend on the slim review seat, the /pr-review done marker, required checks and `human-signoff`, all unchanged.
- Positive: once slice 4 merges, planners no longer write or review a merge verdict.
- Negative: an off-lane parity branch loses its advisory note. Condition (5) still flags golden and capture changes.
- Negative: the legacy golden reader stays until no queued or open plan uses a golden token. It can be deleted then.

## Lineage

This ADR retires the plan-flag parts of [ADR-0323](0323-ci-decides-merges.md), [ADR-0104](0104-verification-only-doc-refresh-auto-merge.md), [ADR-0289](0289-docfix-split-review-pile.md) and [ADR-0292](0292-jsb-parity-lane.md).

## References

- `tools/postplan-harness/harness/armable.py`
- `tools/postplan-harness/harness/holdrepeat.py`
- `tools/postplan-harness/harness/planfile.py`
- `bin/check-plan`
