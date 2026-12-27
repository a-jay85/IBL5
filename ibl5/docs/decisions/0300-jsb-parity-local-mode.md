---
description: ADR-0300. The JSB parity loop commits captures and ports to one local branch, jsb-parity-integration, and opens one owner-held PR per fully matched sim day. It replaces the per-row capture and port PRs.
last_verified: 2026-12-27
---

# ADR-0300: JSB parity local mode

**Status:** Accepted
**Date:** 2026-12-01
**Deciders:** repo owner

## Context

The parity loop opened a capture PR and a port PR for every mismatch row. In 8 days, 13 port PRs merged. Each one waited between 10 minutes and 23 hours on master before the loop could go on. Most of the loop's time went to waiting on merges.

## Decision

The loop commits captures and ports to one local branch, `jsb-parity-integration`. It merges `origin/master` into that branch at every `begin` and runs the CI engine checks each round. When the next full sim day replays with zero divergence, it opens one PR that the owner holds. Merge detection reads a marker file on `origin/master`. The branch resets to master only after a merge-tree proof that nothing is left over.

Two new scripts carry this:

- bin/jsb-port-local runs one detached headless port session on the integration branch. It verifies the pin and the CI engine set, and resets to the pre-port HEAD on failure.
- bin/post-merge-steps/jsb-parity-switch moves the live loop to local mode. It folds the open #4449 port into the branch, merges the jsb-native branch, migrates the ledger, swaps the session prompt and reinstalls the watcher.

This replaces the loop-driving parts of [ADR-0292](0292-jsb-parity-lane.md) and [ADR-0266](0266-trace-pinned-golden-clearance.md). The harness lane code stays in place: `armable.py`, `trace_pinned.py` and `parity_lane.py`.

### Headless fork: day PRs stay owner-held

A day PR mixes captures and engine ports on a branch that is neither `jsb-port-` nor `jsb-capture-`. The harness never arms it. Every day PR is generated with `auto_merge: false`, so the owner reviews each one. This was decided with no owner present, and the safest option won.

## Alternatives Considered

- A new armable "parity-day" lane. Rejected for now. It would let the loop merge engine changes with nobody looking, and it means loosening the merge rules in `armable.py` and `trace_pinned.py`. It can be a follow-up PR if the owner wants it.
- Keep per-row PRs and shorten the wait. Rejected because the wait comes from merge order on master, which the loop does not control.

## Consequences

- Positive: the loop no longer waits on master between rows.
- Positive: the owner reviews one PR per sim day instead of many.
- Negative: a day PR is larger and every one needs the owner.
- Negative: the integration branch can drift from master. The `begin` merge turns a conflict into a blocker.

## References

- bin/jsb-port-local
- bin/post-merge-steps/jsb-parity-switch
- `tools/jsb-parity/shipped.json`: the marker file.

## Update 2026-12-03: day PRs no longer wait for the owner

Post-plan arms every PR it opens, so a parity day PR no longer holds for owner review. A day PR that changes golden files needs a `Golden-change:` line in its body. See [ADR-0323](0323-ci-decides-merges.md).

## Update 2026-12-27: a port after a landed route earns the row another route

A row is exhausted when it has three or more ports, and its last port changed no engine logic and named no missing capture field. The loop asks for a route plan for such a row. It used to park the row whenever its last route had closed at the current miss.

The loop now also compares port counts. It still hands the row to an upstream owner, or holds it for a same-run capture, before it applies this rule.
If the route landed and the row has ported since, the loop routes the same row again.
The failed port is evidence that the earlier route did not have. A row with no port since that route still parks until the miss moves, so each port earns at most one more route.

On 2026-12-08 the old rule parked pl-0011, which owned the miss at day 1 draw 1514. The loop then routed pl-0031, which does not feed pl-0011. That route plan ended up describing work in pl-0011's code. The rule lives in `_stuck_route` in jsb-native's `tools/parity_loop/loop.py` (backlog 2301).
