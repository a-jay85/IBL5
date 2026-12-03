---
description: ADR-0292. A jsb-port-* or jsb-capture-* PR arms on green CI with no owner step when every changed path is on its branch kind's allowlist, and the parity loop parks rows whose replay result blocks them.
last_verified: 2026-12-03
---

# ADR-0292: JSB parity lane

**Status:** Accepted
**Date:** 2026-11-29
**Deciders:** repo owner

## Context

The JSB parity loop opens two kinds of PR: `jsb-port-*` ports and `jsb-capture-*` captures. Both waited on the owner. Condition (5) holds every headless golden or capture change, and condition (7) holds the plan's `golden-new` or `trace-pinned` token unless the trace-pinned evidence check returns `ok`. PR 4229 (a port) held on (5), (7) and (12). PR 4252 (a capture) held on (5) alone. On the loop side, five replay-result blockers paged the owner and stopped the loop, even though the next untraced row was ready to try. The owner asked for parity PRs to arm on green CI and for stuck rows to stop paging.

## Decision

**What arms.** A `jsb-port-*` or `jsb-capture-*` PR arms on green CI with no owner step when every changed path is on its branch kind's allowlist. The port allowlist holds `.go` files directly in `engine/internal/sim/` other than the golden driver `golden_test.go`, the two sim golden files, the branch's own `engine/trace-evidence/<branch>.json`, and `engine/docs/jsb-trace-capture.md`. The capture allowlist holds flat `engine/testdata/jsb-captures/*.jsonl` files that are present, larger than 0 bytes, and at most `MAX_CAPTURE_BYTES`. `tools/postplan-harness/harness/parity_lane.py` computes the verdict, and the runner passes it to arming as `ArmInputs.parity_lane`.

**What it lifts.** The lane lifts condition (5) and condition (7). Both lifts cover only a plan whose hold tokens all sit in {trace-pinned, golden-snapshot, golden-new}. `golden-new` is in the set because gate 14(f) assigns it to captures and to golden ports with no capture on base. When the plan says `auto_merge: false`, the (7) lift also needs at least one parsed hold token. A held plan whose `hold_trigger:` line is missing or did not parse keeps the owner hold.

**What still holds.** Red CI (15), plan fidelity (12), executable mutations (19), every other condition, and any plan hold token outside that set all still hold.

**Fail closed.** A missing diff, a git error, a bad path shape or a missing capture file gives no lane. A parity branch off the lane takes a (7) hold even when its plan says `auto_merge: true` or the run has no plan. An owner OK or a trace-pinned lift still clears that hold. The runner checks the owner's diff record on any parity branch that carries `human-approved`, even when the plan does not say `auto_merge: false`.

**Self-protection.** The fence module and the lift rule live under `tools/postplan-harness/`, which no allowlist covers. Arming runs the main checkout's harness (ADR-0092), so the harness never judges a PR by that PR's own harness edits. `parity_lane.py` is in `_ARMING_PATHS` in `tools/postplan-harness/harness/gate_backtest.py`.

**Loop side.** Replay-result blockers park their row, and the loop moves to the next untraced row. The owner gets one DM, `all-parked`, only when no untraced row is left and no port is in flight. The loop uses lane wording only after `harness/parity_lane.py` exists in the IBL5 main checkout.

**Replay evidence.** On the lane, PR 4229 still holds on (12) alone and PR 4252 arms. `tools/postplan-harness/tests/test_parity_lane_replay.py` replays both.

## Alternatives Considered

- **Widen `trace_pinned.allowlist_verdict`.** Add capture and evidence-free port rules to the trace-pinned check. Rejected because that function proves a trace-pinned port, and loosening it would weaken the ADR-0266 evidence lift for every caller.
- **One union allowlist.** Use one list for both branch kinds. Rejected because a capture branch could then ship sim code with no port plan.
- **Require trace evidence on ports.** Lift (7) only when `trace_pinned_evidence` is `ok`. Rejected because PR 4229 shows that this keeps the owner step on most ports. Plan fidelity (12) and CI gate code quality instead.
- **A new condition 22.** Rejected because it would touch the condition count, the paths-drift test and the second-review clearable set for no gain. The fallback hold rides condition (7).

## Consequences

- Positive: the loop's port and capture PRs merge with no owner step when they stay inside the fence.
- Positive: a stuck row no longer stops the loop or pages the owner.
- Negative: a capture whose header is wrong but plausible now lands with no owner review of the header. Plan fidelity and CI stay as the checks. Arming does not check the trace-pinned perturbation run on the later port: `parity_lane_lifts` lifts conditions (5) and (7) without reading `trace_pinned_evidence`. A failing run stops that port only when its plan lists `harness.trace_pinned check` as a Verification Matrix row with no `one-time-check` tag, because prefire and the Plan checks job rerun that row. `bin/check-plan` only asks that the command appear in the plan body, and only when the plan carries the `trace-pinned` token.
- Negative: nothing re-checks arming when an armed PR gets a new push. That gap predates this ADR and has its own backlog issue.

## Lineage

This ADR replaces two rules. ADR-0266 held every capture PR for the owner's OK. ADR-0286 routed the loop's capture PR to the owner the same way. Both ADRs stand for everything else. A capture PR outside the parity lane still holds on condition (5).

## References

- `tools/postplan-harness/harness/parity_lane.py`: the path fence.
- `tools/postplan-harness/harness/armable.py`: `parity_lane_lifts`, `parity_lane_fallback_holds` and the condition (5) and (7) branches.
- `tools/postplan-harness/runner.py`: both arming input paths pass `parity_lane`.
- `tools/postplan-harness/tests/test_parity_lane.py` and `tools/postplan-harness/tests/test_parity_lane_replay.py`.
- `engine/docs/jsb-trace-capture.md`: the runbook's `## JSB parity lane` section.
- `ibl5/docs/decisions/0266-trace-pinned-golden-clearance.md` and `ibl5/docs/decisions/0286-in-repo-jsb-trace-captures.md`.

## Addendum 2026-12-01: superseded in part by ADR-0300

[ADR-0300](0300-jsb-parity-local-mode.md) supersedes the loop-driving parts of this ADR. The loop no longer opens a PR per row. It commits to one local branch and opens one owner-held PR per sim day. The lane code in `armable.py`, `trace_pinned.py` and `parity_lane.py` stays in place.

## Update 2026-12-03: regular files only, and the owner OK carries on the fallback hold

The path fence reads each changed path's mode and size from the committed HEAD tree
(`git ls-tree -l`). A path is in the lane only when HEAD holds it as a regular blob, mode
100644 or 100755. A symlink, a gitlink or a folder at an in-lane path name sends the PR to
the fallback hold. A port path HEAD lacks is a deletion and stays in the lane. A capture
path HEAD lacks gets no lane. The fence reads the tree mode because a gitlink committed
with no checkout directory looks like a deletion to `lstat()`.

When `.github/workflows/human-signoff.yml` strips `human-approved` after post-plan's own
fix commits, an off-lane parity PR with no `auto_merge: false` resolves its owner approval
as `unchecked`. Post-plan runs `bin/owner-approve --carry` for that PR when the fallback
hold is what holds condition (7), as it already did for the dropped states.
