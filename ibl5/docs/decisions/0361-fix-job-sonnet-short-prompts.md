---
description: bin/pr-fix-job-prompt builds each /pr-burndown fix-job prompt from one template plus the session's chores, and a job marked simple runs on Sonnet first with at most one Opus retry.
last_verified: 2026-12-20
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0361: Build fix-job prompts from a template and run simple jobs on Sonnet first

**Status:** Accepted
**Date:** 2026-12-20
**Deciders:** post-plan harness (auto-draft)

## Context

`/pr-burndown` runs each fix job as a headless session. Until this PR, the skill text held the whole job prompt as a block of about 50 lines. The parent session copied that block into a file for each PR and replaced every placeholder by hand. The block carried the rules that keep a job safe: the check for a live post-plan run, the rebase steps, the merge limits and the status words that the waiter reads. No test covered the copy.

`bin/pr-refire-after-job` also ran every fix job on Opus, even when the parent session already knew the exact change and the check that proves it.

`bin/adr-check` flagged two new scripts of at least 50 lines: `bin/pr-fix-job-prompt` and its harness `bin/test-pr-fix-job-prompt`. This record explains why they exist and how they choose the model for a job.

## Decision

The parent session writes only the chores for a fix job. `bin/pr-fix-job-prompt` adds every fixed rule from `.claude/skills/pr-burndown/fix-job-template.txt`.

- **Inputs.** The script reads the branch and state from GitHub, and finds the worktree and the plan itself. The caller picks one of three endings with `--end`: `arm`, `not-ready` or `look`.
- **Refusals.** It exits 2 and writes no prompt for a PR that is closed or unreadable, for missing chores, or for bad arguments. It exits 7 when the prompt file exists and its job is still running.
- **Literal text.** It fills the template in one pass, so quotes, `$` and `@@` inside a chore stay as written.

The caller passes `--simple` only when the cause and exact change are known, a check in the worktree proves each chore, no design choice is open, and any expected conflict is a keep-both. The script then ends the prompt with the line `fix-job-tier: simple`. `bin/pr-refire-after-job` matches that whole line and runs the job on Sonnet. If the first line of the result does not start with `pass:`, it reruns the job once on Opus, with a preamble that points at Sonnet's result and log. Two results get no retry: `blocked: post-plan run live` and `blocked: rebase conflict with master`. A prompt without the line runs one Opus call as before.

Each simple job appends its outcome to `prep-outcomes.tsv` in the `com.ibl5.pr-refire` log folder. `bin/test-pr-fix-job-prompt` checks the prompt text and proves that the launcher matches the tier line the script writes. `bin/test-pr-refire-after-job` covers the retry rules. `.github/workflows/harness-legs.txt` lists the new harness so that CI runs it. The test for when a job counts as simple lives in the skill text, and no script enforces it.

## Alternatives Considered

- **Keep the prompt block in the skill.** The parent session would go on copying it for each job. Rejected because: the session spends output on fixed text each time, and a copy can drop or change a safety rule without any test failing.
- **Build the prompt inside `bin/pr-refire-after-job`.** Rejected because: that script already launches jobs, waits for them and re-fires post-plan. A separate script writes a prompt file that the session can read before it starts a job.
- **Keep every job on Opus.** Rejected because: a job with a known change and a check that proves it needs little judgment, and the Opus retry covers a Sonnet miss.
- **Run every job on Sonnet first.** Rejected because: a failure with an unknown cause, a second round on a PR, and jsb-native engine work need more judgment. A Sonnet miss there adds a wasted run before Opus starts.
- **Retry until the job passes.** Rejected because: a second Opus run would likely meet the same block. One retry caps the cost, and the result then goes to the owner's session.

## Consequences

- Positive: every fix job gets the same safety rules and the same result format, and a rule change is one edit to the template.
- Positive: the parent session writes a short chores file in place of the full prompt.
- Positive: the outcome log shows how often Sonnet passes, so the owner can judge whether the simple tier pays off.
- Negative: a Sonnet miss costs a Sonnet run plus an Opus run. The time limit applies to each run, so a simple job can take up to twice as long.
- Negative: the Opus retry starts in a worktree that Sonnet may have left half-changed. The preamble tells it to inspect that state first, and no script checks that it does.
- Negative: the Sonnet call uses a 5-minute prompt cache. A comment in the launcher puts it at about 11% cheaper on the 56 of 82 past jobs that never waited over 5 minutes, and about 5% dearer across all 82. Simple jobs are told not to wait for CI for that reason.
- Negative: the parent session can mark a hard job as simple, because it makes that call from the skill text alone.
- Negative: the repo gains two more scripts and a template to maintain.

## References

- `bin/pr-fix-job-prompt`
- `bin/test-pr-fix-job-prompt`
- `.claude/skills/pr-burndown/fix-job-template.txt`
- `.claude/skills/pr-burndown/SKILL.md`
- `bin/pr-refire-after-job`
- `bin/test-pr-refire-after-job`
- `bin/lib/plan-resolve.sh`
- `.github/workflows/harness-legs.txt`
- `ibl5/docs/decisions/0263-prefer-script-waiters.md`
- `ibl5/docs/decisions/0329-pr-burndown-sonnet-prep-root-cause.md`
