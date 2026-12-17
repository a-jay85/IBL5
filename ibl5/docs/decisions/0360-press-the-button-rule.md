---
description: A session that changes what a button, form or admin step does presses it on a local copy of real data, fixes what breaks, and adds an E2E test of the success press. The slim reviewer holds a PR that lacks that test.
last_verified: 2026-12-17
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0360: Press a changed button on real data and pin it with an E2E test

**Status:** Accepted
**Date:** 2026-12-17
**Deciders:** post-plan harness (auto-draft)

## Context

PR #4642 reached the owner with no browser run of its main buttons. Its E2E spec said a success would change the shared test database, so it tested only refusals. ADR-0351 asks a plan to name a proof test, but that covers plans only, and a refusal test could still pass as proof.

PR #4827 showed what a press on real data finds. A session checked two awards buttons against real data and found that they rejected every click. It fixed them and added tests that press both.

This PR turns that practice into a new agent rule, `.claude/rules/press-the-button.md`. `bin/adr-check` flags every new rule file as an operational convention for agents, so this record explains why the rule exists.

## Decision

A session that changes what happens when someone presses a button, submits a form or runs an admin step does three things before it ships:

1. It presses each changed control in a browser on a worktree stack loaded with a copy of production data. It never presses a control on the live site to test it.
2. It fixes any bug in that control's own path in the same PR, even when an older PR caused the bug. It files a backlog issue for anything else.
3. It adds an E2E test that presses the control, waits for the success message and checks what was saved. The test sets up its own rows and removes them afterwards.

A test that only checks a refusal does not count. Changes to looks or wording, and refactors that keep the result the same, are out of scope.

The slim reviewer enforces the test through the Button check in `.claude/agents/pr-slim-reviewer.md`. It reports `important` when no success test exists or when the tests only check refusals, with or without a plan. An `important` finding holds the PR for the owner. When no E2E test can press the control, the author writes a `**Button test:** none: <reason>` line, and the reviewer reports that line as `important` too. A case in `tools/postplan-harness/tests/test_slim_review.py` fails if the Button check loses this wording.

## Alternatives Considered

- **A bot that runs every PR.** PR #4830 proposed requiring tested proof before a PR reads as ready. Rejected because: the owner chose a smaller rule on 2026-12-17. The session that made the change presses the control, and the existing E2E job reruns the test.
- **Only the ADR-0351 Proof line.** Rejected because: ad-hoc work has no plan and so no Proof line, and the line did not say that a refusal test fails as proof.
- **A CI script.** It would look for an E2E test that matches the changed control. Rejected because: a script cannot reliably tell whether a diff changes a button's result, or whether a test reaches the success path. The slim reviewer already reads the diff and can open the test.
- **PHPUnit tests as proof.** Rejected because: they do not press the control in a browser, so they can pass while the button rejects every click.

## Consequences

- Positive: the session finds a broken button before the owner does, and the E2E test catches a later break.
- Positive: the rule covers ad-hoc work as well as planned work, and it adds no new script, hook or workflow.
- Negative: each button change takes longer, because the session starts a stack with real data and writes a test that cleans up its own rows.
- Negative: no gate checks that the session did the press on real data. The reviewer reads the test and does not press the control itself.
- Negative: the Button check relies on the reviewer's judgment, so it can miss a changed control or hold a PR that needed no test.
- Negative: the full rule loads only when a session touches a file that matches its `paths:` list. For other files, the session sees only the short pointer in `.claude/rules/work-triage.md`.

## References

- `.claude/rules/press-the-button.md`
- `.claude/rules/work-triage.md`
- `.claude/agents/pr-slim-reviewer.md`
- `.claude/skills/plan/_architect-contract-detail.md`
- `tools/postplan-harness/tests/test_slim_review.py`
- `ibl5/tests/e2e/smoke/updater-awards.spec.ts`
- `ibl5/docs/decisions/0328-slim-pr-reviewer.md`
- `ibl5/docs/decisions/0351-retire-outcome-bot.md`
