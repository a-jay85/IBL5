---
description: The conditional parts of plan/SKILL.md Steps 4.5 and 5 (the missing-check pass, drift remediation, staleness remediation), each loaded by the /plan orchestrator one section at a time and only when its trigger fires.
last_verified: 2026-12-24
---

This file is Read-on-demand only, one section at a time. Never Read it whole. The SKILL.md Step 4.5 stub and two pointers in `_validate-and-write.md` § Step 5 each name a section and the `awk` command that loads it.

## Step 4.5: Build the missing check

A plan carries no merge verdict, so this step has one question: what check is still missing from the plan? Run it yourself once Step 4 passes. Opus owns it, and it is never delegated. The forcing question is: **"What would I add so that no person has to check this by hand?"** Apply it to every Truly-manual row and every verification gap Step 4 turned up.

**Mechanizable gaps.** A gap is mechanizable when its only basis is one of:
- a **verification gap** (gate 15): correctness is silent, integration-only, observable-only-in-prod, or "I can't tell mechanically whether it works";
- a **reversible schema tightening** (gate 14c): a `varchar` narrowing, or a length / `NOT NULL` add;
- a **dischargeable security surface** (gate 14b): a state-free extraction, a pure-function move, or a validator that never sees actor identity, where the safety property is a *structural* invariant a test can assert;
- a **CI/config/tooling** change you "can't verify."

Build the check: add the mechanization phase (a lever-3 self-check from Verification-gap mechanization, the Schema-safety guard, or the Security-surface mechanization assertion) and its matrix rows. When no check can be built, state concretely why in the Approach section. "It would be effort" is no reason; "the only signal is subjective human perception of X" or "the asserting artifact does not exist until prod" is.

**Gaps that stay manual.** Do not push these toward a script:
- **subjective UI/UX taste** (gate 14a/d): a genuine look-and-feel or flow judgment keeps its Truly-manual row with a `vr:` cell;
- an **irreducible security surface** (gate 14b): a check that genuinely carries actor identity (`$loggedInTeamID`, session, current user), a new POST/form endpoint, a new SQL construction site, or new user-facing output rendering. Encode the defense and name the surface in the Approach section. A pure rewrite of an existing query carries its committed equivalence evidence rows (gate 14b);
- an **irreversibly-destructive or design-data-blocked** change (gate 14c): DROP / lossy backfill / in-place data mutation, a column-rename sweep, an FK-ordering migration, or a migration whose *target shape* depends on prod data unreadable from CI;
- a **bootstrap hazard** (gate 14e): the diff rewrites the rule that governs its own merge. A gate weakening (a previously rejected input now passes) is mechanizable: build a test that feeds the gate an input it must still reject. Making a gate stricter is not weakening. Touching a workflow, `bin/check-*`, `bin/lib/pr-*`, `tools/postplan-harness/`, or `/post-plan` prose on its own is not a trigger either; when its correctness is merely unverified, it takes the mechanizable path above;
- a **golden-snapshot or capture change** (gate 14f): the plan declares `golden_change: <reason>` in its line-1 frontmatter;
- a **recorded-and-unresolved design fork** (gate 14g): the Approach section records it.

**Second challenge.** A claimed `pre-prod-exception:` marker. Run this whenever the plan carries one (Step 4 gate 16), *independently* of the check-building pass above. Same adversarial posture, same **reducible / intrinsic** vocabulary, and the forcing question is slice-level. Do not ask *"is this testable pre-prod?"*, which invites a yes/no about the whole feature and gets answered "no". Ask:

> **"Which slice of this is intrinsic — and what am I building for the rest?"**

Apply the reducible/intrinsic split from gate 16. The default answer for a `bin/<name>-tick`-class script is fixed: scheduling and the network/credential boundary are intrinsic; everything else is reducible, and the exception does not cover it. Gate 16's resolution list has the moves.

**A plan claiming the exception over a whole artifact is claiming too much. Reject it** and send it back to build the reducible slice's exercise path. "The daemon can't run on my laptop" is a claim about *registration*, not about the code the daemon runs. <!-- slop-ok -->

**The failure this challenge exists to prevent, concretely:** an exception claimed over the integration's **logic**, licensed by a Verification Matrix that reads fully green because its only coverage of the live boundary is a stub (the `bin/lib/bug-pipeline-test-stubs.sh` shape). The stub proves the caller called the stub. Nothing then verifies the real service does the thing — and the gap ships behind a green matrix *plus* a recorded, plausible-sounding exception. That pairing is worse than an openly uncovered plan, because it reads as covered and no later gate re-opens it. <!-- slop-ok -->

**Disposal.** An exception that survives the challenge is recorded as `pre-prod-exception: <reason>` naming **which slice** is intrinsic — scheduling, reachability, or credential — never the artifact as a whole and never the plan as a whole, plus its one-line entry in `## Pre-prod Exception Justification`. In the same plan, the reducible slice still gets its pre-prod exercise path **built**, with its own matrix rows. An exception is never a whole-plan escape, and it is never satisfied by deleting the row it was claimed against. <!-- slop-ok -->

<!-- end: step-4.5 -->

## Drift remediation

```
SCAF=$(awk '/<!-- PLAN OUTLINE/,/-->/' "$DRAFT" \
  | grep -cE '^[[:space:]]*[0-9]+\.[[:space:]]+(Phase|Step)[[:space:]]*[0-9]')
BODY=$(grep -cE '^##[[:space:]]+(Phase|Step)[[:space:]]*[0-9]' "$DRAFT")
if [ "$SCAF" -gt 0 ] && [ "$BODY" -gt "$SCAF" ]; then
  # first body phase heading beyond the scaffold's declared count
  EXCESS_LINE=$(grep -nE '^##[[:space:]]+(Phase|Step)[[:space:]]*[0-9]' "$DRAFT" \
    | awk -F: -v n="$SCAF" 'NR==n+1{print $1}')
  # first NON-phase level-2 heading at/after it; else end of file
  CLOSE_LINE=$(awk -v s="$EXCESS_LINE" \
    'NR>=s && /^## / && !/^##[[:space:]]+(Phase|Step)[[:space:]]*[0-9]/ {print NR; exit}' "$DRAFT")
  if [ -n "$CLOSE_LINE" ]; then END=$((CLOSE_LINE-1)); else END='$'; fi
  sed -i "" "${EXCESS_LINE},${END}d" "$DRAFT"   # macOS BSD sed: -i takes an empty-string suffix
fi
bin/check-plan --draft "$DRAFT"
```

Re-run the check **once**. If it still exits non-zero, stop and report — do not loop; an unbounded retry burns the run, exactly as the Turn-1 outline retry is bounded. The deleted prose is recoverable from the architect's transcript if it mattered; a drifted plan silently shipped is not. <!-- slop-ok -->

Re-sends sent after a drift remediation count toward the same cap of 2 per run, with no separate budget.
<!-- end: drift-remediation -->

## Staleness remediation

**Put the cue on the token's own physical line.** The guard tests `grep -F <token> … | grep -E <cues>` line by line, and plans hard-wrap, so a cue that opens the sentence one line above does not count. Find the token's line and place the cue adjacent to its backtick span:

```
`ibl5/classes/Module/ModuleAccessControl.php` (example) (moved from `ibl5/classes/ModuleAccessControl.php` (example))
```

| What the token actually is | Repair |
|---|---|
| A typo (the path exists at a different name) | Correct the path. No cue needed; a live path never flags. |
| Created, moved or renamed by this plan | Add a same-line cue from `_architect-contract.md` § Any path a plan cites: `— NEW`, `Create`, `Write`, `moved from`, `→`. |
| Cited only as an alternative this plan rejected | Move the line under a non-dependency heading (`## Out of Scope`, `## Non-Goals`, `## Rejected`, `## Alternatives`). |
| Illustrative path, never real | Append `(example)` after the closing backtick (`bin/check-docs` convention). |
| A path you cannot resolve to anything | Escalate (see below). |

A `>` blockquote is **not** a safe position; quoted prose is scanned exactly like body prose. A fenced code block is.

**Escalation.** After 3 attempts, or immediately for a token with no resolvable target: stop remediating and do not loop further. Never delete the plan. Leave the plan file on disk and skip Step 5.5. A plan whose sweep never clears stays out of the queue because `bin/check-plan-staleness` fails. Report each unresolved `STALE:` token and why it could not be resolved. The plan is written for a human to pick up.
<!-- end: staleness-remediation -->
