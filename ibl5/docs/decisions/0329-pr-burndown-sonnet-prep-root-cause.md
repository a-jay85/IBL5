---
description: /pr-burndown groups red PRs by a CI root-cause key that bin/pr-ci-key reads from the first failed Actions log, launches one fix job on the lead PR of each group, and has each sibling cherry-pick the lead's fix commit and re-run the red check.
last_verified: 2026-12-06
---

> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0329: Group red PRs by a CI root-cause key and fix each shared cause once

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** post-plan harness (auto-draft)

## Context

`/pr-burndown` launched one fix job per red PR. Each job is a full Opus session with its own worktree stack. On 2026-12-06 one master change to `bin/run-shell-harnesses` turned the plan-check mutation rows red on 6 open PRs. Six jobs would each have spent a session finding the same cause and pushing six separate fixes. The skill had no way to see that several red PRs failed for one reason. `bin/adr-check` flagged the two new developer tools this PR adds for that purpose: `bin/pr-ci-key` and its harness `bin/test-pr-ci-key`.

## Decision

`/pr-burndown` reads a grouping key for each red PR with `bin/pr-ci-key N` before it launches fix jobs. The script picks the run of the first failed Actions check, skipping `All checks settled` and `human-signoff`. It prints the failed job's name, a tab, and the first of these from `gh run view --log-failed`: the first line that starts with `FAIL`, the text of the first `##[error]` line unless it only reports an exit code, or the last plain line before that error. It skips PHPUnit banners and separator bars. It replaces timestamps, SHAs and PR numbers with fixed tokens, so one cause on two PRs prints one key. It exits 1 with no output when it finds no failed check or no key, and 2 on bad arguments.

PRs that share a key form a group. The skill launches one job on the group's highest-ranked PR (the lead) and queues each sibling behind it. The lead fixes the cause in one commit with nothing specific to its own PR and writes `fix-commit: <sha>` to its `.result`. Each sibling job then cherry-picks that commit, re-runs the check that was red, and fixes its own cause if the check still fails. Two causes can print one key, so the sibling re-run is what proves the shared fix applies. When the lead reports that the check also fails on master, the skill holds the siblings and says the fix belongs on master. A PR with no key gets its own job. `bin/test-pr-ci-key` runs in the shell harness legs listed in `.github/workflows/harness-legs.txt`.

## Alternatives Considered

- **Keep one fix job per red PR.** Rejected because a shared cause costs one full session per PR and leaves several different fixes for the same break.
- **Group on the failed check name alone.** Rejected because one check, such as Plan checks or PHPUnit, fails for many unrelated reasons, and the key needs a line from the log to tell them apart.
- **Lead pushes to siblings.** The lead job would push its fix to every sibling branch. Rejected because the lead would touch other worktrees and start extra Docker stacks. Each sibling job already rebases, re-runs its check and arms its own PR.
- **Group by hand from the burndown table.** Rejected because the agent would have to open every red log, and nothing would make the key stable from one run to the next.

## Consequences

- Positive: one shared CI break costs one diagnosing session, and the siblings only cherry-pick and verify.
- Positive: the key is stable across PRs and runs because the script replaces SHAs, timestamps and PR numbers.
- Negative: the fallback key, the line before the error, can be a line that passed. The skill tells the agent to read one red log before it groups on a key that names no failure.
- Negative: siblings wait for the lead's job to finish before their own jobs start.
- Negative: the key reads only the first failed check, so a PR with two unrelated failures groups on the first one alone.

## References

- `bin/pr-ci-key`
- `bin/test-pr-ci-key`
- `.claude/skills/pr-burndown/SKILL.md` § Fix a shared CI failure once
- `.github/workflows/harness-legs.txt`
- `bin/run-shell-harnesses`
