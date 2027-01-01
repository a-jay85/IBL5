---
description: ADR-0380. A CI lint gate, bin/check-workflow-bot-push, fails when a workflow job that pushes master can lose a race with a second run.
last_verified: 2027-01-01
---

# ADR-0380: CI gate for workflow jobs that push master

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** automouse implementation of an owner-queued plan

## Context

Some workflow jobs commit a generated file and push it to `master`. Two `master` runs can overlap, and both then push. Review of [PR #4705](https://github.com/a-jay85/IBL5/pull/4705) found two failure shapes. A job that pulled and pushed once, with no retry and no concurrency group, turned the second run red. A retry loop that ran `exit 0` on a rebase conflict stayed green and dropped the newer numbers.

## Decision

`bin/check-workflow-bot-push` fails a job that pushes `master` unless a rejected push is retried or serialized, and no exit drops the result. The `static-guards` job in `.github/workflows/tests.yml` runs the harness `bin/test-check-workflow-bot-push` (example) first and then the gate.

The gate is stricter than the text of [backlog#2411](https://github.com/a-jay85/IBL5-backlog/issues/2411). That issue asks for "a concurrency group or a regenerate-and-retry loop". The second failure shape has a loop, so the issue rule passes it. A concurrency group also never excuses an exit that drops the result, or a retry loop that can run out of attempts and still pass.

The gate reads shell with `bin/lib/shell-words.py`, the parser that the other shell gates use. That library runs the pinned `shfmt`, and the gate walks its syntax tree. The judging rules sit on top of the tree. Only the values that a variable can hold are still read from text with patterns. A `git push` counts as text only when it is an argument of a command that treats it as data (`echo`, `grep`, `curl`, `git commit` and a few more), or sits in a variable that only those commands use. Any other mention that the walk cannot place is unreadable and fails the gate.

A group alone does not serialize the commit. `actions/checkout` with no `ref:` takes the commit that started the run, so a run that waited still builds on the older commit. The gate accepts a group only when the checkout names the branch, or the step pulls before its `git commit`. A group also does not stop a merge from moving `master`. When a hidden `git pull --rebase` then conflicts, `HEAD` sits on the upstream commit, and `git push origin HEAD:master` sends nothing and returns 0. The gate reports that pair in a grouped job too.

Two jobs keep such an exit today. The gate pins them in a closed list named `KNOWN_DROPS`. Never add to that list.

- `regen-codebase-map` in `.github/workflows/tests.yml`. The winning run's bot commit starts the job again. [PR #5084](https://github.com/a-jay85/IBL5/pull/5084) rewrites this job.
- `regen-schema-dump` in `.github/workflows/migration-safety.yml`. The workflow cancels in-progress runs, which leaves a window of seconds. A fix needs a database rebuild inside the loop.

The gate cannot see these shapes:

- A push inside a script, a composite action or a reusable workflow.
- A step whose `shell:` is something other than bash.
- A script that a step writes to a file with `echo` or `printf` and then runs.
- Which directory a git command works in after a `cd`. With `git -C <dir>` and no `cd`, each directory is judged apart.
- A fetch and a push held by a loop over files.
- A push that an `if` skips when the `if` does not test a pull, fetch, rebase or merge itself, such as one that reads a flag.
- A generator that runs in an earlier step, before the pull.
- A script that a heredoc writes to a file with no shell name on that line and no `chmod` in the step.
- Whether a regenerate loop runs the generator again on each attempt.
- Whether an `exit 1` after the loop can fire, when a command, an `env:` key or an earlier step sets the flag it tests.

## Alternatives Considered

- **The issue rule alone** (group or retry loop). Rejected because: it passes the retry loop that drops newer numbers.
- **A general self-healing rule** that accepts any job whose next run repairs the file. Rejected because: a text scan cannot prove that a next run starts.
- **Bypass markers in the current workflow files.** Rejected because: a marker reads as approval and would be copied to new jobs. A closed list in the gate stays in one place.
- **A tokeniser written for this gate.** The first version had one. Rejected because: reviews kept finding shell forms that it misread, and the repo already has a parser.
- **Fix both pinned jobs in this change.** Rejected because: one job has an open PR and the other needs a database rebuild design.

## Consequences

- Positive: a new job that pushes `master` without a retry or a group fails CI.
- Positive: the harness replays both failure shapes from real history, so a broken matcher fails loudly.
- Negative: the gate can miss the shapes listed above.
- Negative: the gate needs the pinned `shfmt`. Without it the gate exits 2.
- Negative: two known drops stay until someone fixes those jobs.

## References

- `bin/check-workflow-bot-push`
- `bin/test-check-workflow-bot-push` (example)
- `bin/lib/shell-words.py`
- `bin/check-workflow-concurrency-key`
- `.github/workflows/tests.yml`
- `.github/workflows/migration-safety.yml`
- `.claude/rules/meta-tooling-bar.md`
