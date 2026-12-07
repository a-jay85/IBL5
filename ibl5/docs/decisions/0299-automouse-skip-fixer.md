---
description: "Automouse skip fixer: a Claude session fixes class-b skipped plans and ships each fix as a PR that merges on green CI."
last_verified: 2026-12-07
---

# ADR-0299: Automouse skip fixer

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** owner

This decision supersedes the design in PR #4463, which never merged.

## Context

A class b skip stops an automouse plan until the owner edits it. Class b is a plan defect, such as a Verification Matrix row with no realised check or a planned test file that was never written. About 2 to 3 such skips happen each week: 8 of the 27 skip reports since 2026-11-15.

A fixer that edits a plan or its tests can also weaken a check until it passes.

## Decision

`bin/automouse/run` starts a detached skip fixer for each plan a run skipped. `bin/automouse/skip-classify` sorts each skip report into class a (owner decides), b (the fixer may try) or c (environment, report only). Class a is the default, so an unknown shape never reaches a model.

For a qualifying skip, `bin/automouse/skip-fixer` runs one headless Opus session on a work copy of the plan. The wrapper then does the rest itself:

1. It commits the session's test edits.
2. It runs the gates from the main checkout: `bin/lib/plan-matrix-assertions`, plan conformance and `bin/check-plan`.
3. It installs the copy with one rename.
4. It ships with `bin/post-plan-now --auto --plan <plan>`.

The live plan stays untouched until the install, so a killed run leaves no fixer edits beside it. A fixer PR merges on green CI under [ADR-0323](0323-ci-decides-merges.md), like every other PR. A UI diff still waits for the `human-approved` label.

Each exit before the ship call takes the fixer commit off the branch and puts the original plan back. When `bin/post-plan-now` refuses or pauses after the ship call, the commit and the installed plan both stay.

The session must leave the main checkout alone. The wrapper compares the main checkout's tracked and untracked content, its HEAD, its git hooks and its local git config before and after the session, and fails the fix on a change.

The owner also decides these cases and gets a post in #errors: rebase conflicts, a fix that needs a `(one-time-check:)` tag, and a plan that needs the Opus judge.

Run controls:

- A lock under `skip-fixer/` allows one session at a time.
- The launch passes the skipped link's mtime, so a newer skip or a requeue stops the fixer.
- `bin/automouse/run` gives a slug at most two fixer attempts.
- The next automouse run posts once for a fixer that died with no outcome after two hours.
- The wrapper starts no session when `usage_zone` says drain or stop, and posts once with the rerun command.
- A `bin/post-plan-now` exit 75 posts nothing, because the coordinator replays that run after the reset.
- `AUTOMOUSE_SKIP_FIXER=0` is the off switch.

## Alternatives Considered

- **Auto-ship behind a plan-diff gate.** PR #4463 shipped fixes unattended when a script comparing the plan before and after the session found no loosened assertion. Rejected because: 14 of the 27 unresolved review threads on that PR were ways a session could fake a test and still pass the script. A string-level check cannot prove a rewritten assertion is as strong as the original. Fixer PRs still merge without the owner under ADR-0323. The wrapper's own gates and CI decide the merge, and no plan-diff script does.
- **Let the session classify the skip.** Rejected because: fixtures cannot test a model's choice, and a model errs toward trying.
- **Tell the session to run the gates.** Rejected because: a session can skip a step. The wrapper runs them.
- **Hook each `note_skip` call.** Rejected because: it misses disposals made by the post-plan prompt, and it races the runner's worktree cleanup.

## Consequences

- Positive: a skipped plan with a fixable test gap reaches a PR without the owner editing the plan.
- Negative: about 2 to 3 more PRs a week merge on CI alone, so a weak fix is caught only by the gates and CI.

## References

- `bin/automouse/skip-classify`
- `bin/automouse/skip-fixer`
- `bin/automouse/prompt-skip-fixer`
- `bin/test-automouse-skip-fixer`
- `.claude/rules/automouse-workflow-detail.md`
