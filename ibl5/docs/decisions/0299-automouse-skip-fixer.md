---
description: Automouse skip fixer. A detached Opus session repairs a skipped plan's failing matrix rows, gated by a no-loosen allowlist, and ships the fix itself.
last_verified: 2026-12-01
---

# ADR-0299: Automouse skip fixer

**Status:** Accepted
**Date:** 2026-12-01
**Deciders:** owner

## Context

Automouse moves a plan to `skipped/` when its Verification Matrix cannot be realised, a test the plan promised was never written, or a mutation check runs too long. Many of those skips need a small test or matrix edit that the owner then makes by hand. A fixer that edits the plan or the tests can also weaken a check until it passes, which ships a worse gate with no human look.

## Decision

Skipped plans go to a detached skip fixer, one attempt per skip, started at run end by `cleanup_watcher` in `bin/automouse/run`. `bin/automouse/skip-classify` is a script that sorts each skip report into class a (owner decides), b (the fixer may try) or c (environment, report only). Class a is the default, so an unknown shape never reaches a model.

`bin/automouse/skip-fixer` owns every gate, the commit and the ship call. It hands only class b to an Opus session at high effort. The session edits a copy of the plan under the run dir. The wrapper runs `bin/check-plan-no-loosen`, the matrix realiser, plan conformance and `bin/check-plan` from the main checkout. It installs the copy with one rename when the live plan's hash still matches the start, then calls `bin/post-plan-now --auto`.

`bin/check-plan-no-loosen` is a closed allowlist. Outside matrix rows, mutation fences and one final notes section, the plan must match line for line. A row may keep its command or extend it with one `&&` clause. Exemption tags may never increase. Repo edits are appended lines in test files inside the fix scope.

The owner decides these cases and gets a post in #errors: rebase conflicts, a fix that needs a `(one-time-check:)` tag, a plan that needs the Opus judge, and any fix on a branch that touches gate files. The wrapper still gates and commits the gate-file fix, then posts the ship command.

Run controls: a lock under `skip-fixer/` allows one session at a time, the launch passes the skipped link's mtime so a newer skip or a requeue stops the fixer, a slug gets at most two attempts, and the next automouse run posts once for a fixer that died without an outcome after two hours. The wrapper starts no session when `usage_zone` says drain or stop, and posts once with the rerun command. A `bin/post-plan-now` exit 75 posts nothing, since the coordinator replays that run after the reset. The off switch is `AUTOMOUSE_SKIP_FIXER=0`.

## Alternatives Considered

- **Extend `bin/check-plan` with a before/after mode.** `bin/check-plan` judges one plan, so a second job would live in it. Rejected because: a separate script keeps each gate to one responsibility.
- **Let the session classify the skip.** Rejected because: fixtures cannot test a model's choice, and a model errs toward trying.
- **Tell the session to run the gates.** Rejected because: a session can skip a step. The wrapper runs them.
- **Hook each `note_skip` call.** Rejected because: it misses disposals made by the postplan prompt, and it races the runner's worktree cleanup.

## Consequences

- Positive: a skipped plan with a fixable test gap ships without the owner.
- Positive: a fix that loosens a check fails the gate, and the owner gets the post.
- Negative: the allowlist is narrow, so some honest fixes land on the owner.
- Negative: the gate reads test code by text and by Python syntax tree. A new PHP or Go test file that changes shared global state would pass it. The row commands, prefire and post-plan review still run on it.

## References

- `bin/automouse/skip-classify`
- `bin/automouse/skip-fixer`
- `bin/automouse/prompt-skip-fixer`
- `bin/check-plan-no-loosen`
- `bin/test-check-plan-no-loosen`
- `bin/test-automouse-skip-fixer`
- `.claude/rules/automouse-workflow-detail.md`
