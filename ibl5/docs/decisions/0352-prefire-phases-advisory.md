---
description: Prefire's phases stage prints a MISSING-PHASE item as an advisory warning and no longer refuses the fire.
last_verified: 2026-12-14
---

# ADR-0352: Prefire phases stage is advisory

**Status:** Accepted
**Date:** 2026-12-14

## Context

`bin/lib/prefire-verify` runs its `phases` stage first in the `all` order. ADR-0227 records the prefire gate. `stage_phases` first appears in commit 4d576963e (PR #3954). The stage runs `python3 -m harness.conformance --phases`. Until this change it exited 1 on any `MISSING-PHASE:` item, and `bin/post-plan-now` then refused the fire with exit 9.

An audit of fire-point refusals in the Claude session transcripts from 2026-11-15 to 2026-12-14 found 41 refusals. Nine came from the phases stage. All nine were false refusals: the phase cited a file it only read or named as an example, and its work landed in another file. Each fix was a plan edit. The audit found zero real skipped phases. One of the nine came after PR #4204, and that run read an old plan file.

A false refusal costs most in automouse. Three refusals in one night move a plan to `skipped/`, and the owner has to pick it up by hand.

## Decision

A `MISSING-PHASE:` item is advisory. The stage still runs the check and prints each item and its HINT line. It then prints a `WARN phases (advisory, does not block the fire)` line and returns 0, so `bin/post-plan-now` no longer exits 9 on it.

A conformance run that crashes or cannot read the plan keeps exit 3. Every other prefire stage stays fail-closed. Post-plan Phase 5.0 keeps its own conformance check in `tools/postplan-harness/harness/conformance.py`, unchanged by this decision. It still lists a skipped phase in a `## Residual Phases` block on the PR. Since ADR-0328 that hold condition is advisory and does not stop auto-merge. ADR-0216 covers the conformance fixer, which leaves `MISSING-PHASE:` items alone.

## Alternatives Considered

- Delete the phases stage. Rejected because the build agent loses the early hint it acts on, and an advisory stage costs nothing.
- Add an opt-in flag or env var that makes phases advisory. Rejected because every fire-point caller would pass it, so the flag would be a fixed value.
- Teach conformance to ignore files a phase only reads. Rejected because telling a read-only citation from a work target needs intent the plan text does not carry, and post-plan Phase 5.0 shares that code.

## Consequences

- A plan phase whose work was really skipped now reaches the PR with a warning in the prefire log and a `## Residual Phases` note on the PR. Neither blocks the merge. The slim review seat can still hold the PR with an important finding.
- `bin/automouse/prompt-impl` tells the build agent to finish a skipped phase on the warning and to leave a phase that only reads or names a file.
- Revisit this decision if a merged PR ships a skipped phase that the warning had named.

## References

- `bin/lib/prefire-verify` (`stage_phases`)
- `bin/test-prefire-verify` (the `test_phases_*` cases)
- `bin/automouse/prompt-impl`
- `.claude/rules/workflow-continuity-prefire.md`
- `tools/postplan-harness/harness/conformance.py`
- `ibl5/docs/decisions/0227-prefire-verify-gate.md`
- `ibl5/docs/decisions/0216-conformance-fixer-clears-only-via-second-check.md`
- `ibl5/docs/decisions/0328-slim-pr-reviewer.md`
