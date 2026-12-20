---
description: Arming condition 22 and the outcome bot are gone. A behavior plan names the test that proves its Outcome line on a Proof line, and the slim reviewer checks that test. A plan with no automated proof says so, sets auto_merge false, and the slim reviewer holds it for the owner.
last_verified: 2026-12-17
---

# ADR-0351: Retire the outcome bot; a named proof test replaces it

**Status:** Accepted
**Date:** 2026-12-14

## Context

The owner reviewed 35 PRs on 2026-12-14. The outcome bot returned 0 Broken, 2 Works, and Could not check on the rest. 23 of the 35 PRs already carried a test in the diff that proved the ask. 5 needed one more test, and 7 had no automated proof. The bot said Could not check on all 7. The bot's only effect was holding about 17 PRs whose sticky banner still read "armed".

## Decision

This ADR removes a merge gate: arming condition 22 (`pr_outcome_hold`). The owner approved the removal on 2026-12-14.

Gate [OC] in `bin/check-plan` requires a `**Proof:**` line under `## Outcome`. The line names, in backticks, the test that proves the Outcome line. A plan with no such test writes `**Proof:** no automated test: <reason>` and sets `auto_merge: false`, so gate [H] requires the Hold Justification. Post-plan copies the Proof line into the PR body, inside the same span as the Outcome line. The slim reviewer reads the named test. It reports `important` when the test is missing from the diff or does not exercise the ask. It also reports a `no automated test:` line as `important`, and that finding holds the PR for the owner. The `auto_merge: false` flag alone holds no merge (ADR-0328). `bin/lib/outcome-exempt.txt` and `bin/outcome-verdict needs` stay, because they decide which plans need an Outcome line. No bot runs, advisory or otherwise.

## Alternatives Considered

- Keep the bot as an advisory signal. The owner rejected it: the bot returned Could not check on most PRs, so its signal carried almost nothing.
- Add a new harness hold keyed on the PR-body Proof text. We rejected it: it re-creates a merge gate inside post-plan, and the slim reviewer's `important` hold already exists.
- Put the proof in a separate `## Proof` section. We rejected it: `bin/check-plan` and `planfile.py` would each need a second section reader for one line.

## Consequences

- Positive: post-plan no longer runs an Opus call per behavior PR.
- Positive: a could-not-check result can no longer hold a PR.
- Positive: the sticky banner reports the real arm result. A wait or a failed arm call reads "not armed yet", and only a real arm writes the armed marker.
- Negative: the no-test hold rests on the slim reviewer following its definition. No harness code checks it.

## Supersedes

ADR-0336 (outcome proof before a behavior PR arms). The Outcome line and gate [OC] stay. The bot, its head-stamped verdict comment and arming condition 22 are retired.

## References

- `bin/check-plan`
- `bin/outcome-verdict`
- `bin/lib/outcome-exempt.txt`
- `.claude/agents/pr-slim-reviewer.md`
- `tools/postplan-harness/harness/planfile.py`
- `tools/postplan-harness/harness/classify.py`
- `ibl5/docs/decisions/0336-pr-outcome-proof.md`
- `ibl5/docs/decisions/0339-owner-request-auto-capture.md`

## Addendum: button changes need a success press (2026-12-17)

The Proof line covers plans only, and a refusal test could still pass as proof. PR #4642 reached the owner that way. The owner considered a bot that runs every PR (PR #4830) and chose a smaller rule on 2026-12-17.

The session that changes a button, form or admin step presses it on a local copy of real data and fixes what breaks. It then adds an E2E test that presses the control and checks what was saved. The slim reviewer reports `important` when that test is missing or checks only refusals, with or without a plan. The rule is `.claude/rules/press-the-button.md`.

PR #4827 is the evidence. A session working from real data found two awards buttons that rejected every click, fixed them and pinned both with tests.

The reviewer reads the test and does not press the control itself. The required E2E Tests check runs the test.
