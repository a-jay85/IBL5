---
description: Retires the unattended CI-failure autofix phase of bug-pipeline-tick (ADR-0099), because post-plan's CI-fix step and bin/pr-cycle already fix red PRs.
last_verified: 2026-12-13
---

# ADR-0346: Retire the bug-pipeline CI-failure autofix phase

**Status:** Accepted
**Date:** 2026-12-13
**Deciders:** A-Jay
**Supersedes:** [ADR-0099](0099-unattended-ci-failure-autofix.md)

## Context

[ADR-0099](0099-unattended-ci-failure-autofix.md) added a phase to `bin/bug-pipeline-tick` that dispatched a fix agent for open PRs with red CI. The phase ran live from August to September 2026 through a plist key added by hand, and a reinstall wiped that key. `bin/bug-pipeline-cron-setup` writes the plist env and never wrote `BUG_PIPELINE_CI_AUTOFIX_DRY_RUN`, so each reinstall put the phase back in dry-run.

The phase has done no real work since at least 2026-10-30. From 2026-10-30 to 2026-12-13, `~/.claude/logs/ci-autofix.log` holds 46,086 lines. 9,493 are `ci-autofix: dispatching` and 9,493 are `would-dispatch`, one to one, so every dispatch ran in dry-run mode. Zero lines record a published fix, a rejected push, a no-change attempt, an abort or a give-up comment.

## Decision

Delete the phase. Two paths already fix red PRs. Post-plan's CI-fix step in `tools/postplan-harness/harness/cifix.py` uses Opus for up to 3 attempts. `bin/pr-cycle` re-fires post-plan on a new red check and rescues held PRs with red CI, and the launchd job `com.ibl5.watch-pr-cycle` runs `bin/pr-cycle-tick` every 1800 s.

The removal covers these pieces:

- `ci_autofix_main` and every `ci_*` helper in `bin/bug-pipeline-tick`, with the `CI_AUTOFIX_*` vars.
- Four `bpgh_*` helpers in `bin/lib/bug-pipeline-gh.sh`.
- `bin/bug-pipeline-ci-autofix-prompt` (example) and `bin/test-bug-pipeline-ci-autofix` (example).
- The CI-autofix seam guards in `bin/bug-pipeline-e2e`, and the matching seams in the test environment and stubs.

`bin/pr-ci-key` stays.

## Alternatives Considered

- **Turn live mode back on.** Set `BUG_PIPELINE_CI_AUTOFIX_DRY_RUN=0` in the cron setup. Rejected because: a second fixer would push to the same PR branches as post-plan's CI-fix step.

## Consequences

- Positive: each red PR has one fewer fixer, so the tick can no longer race post-plan on a branch.
- Positive: the e2e guards on `BUG_PIPELINE_CI_AUTOFIX_*` went with the code they protected.
- The operator may delete `~/.claude/logs/ci-autofix.log`, `ci-autofix-scan-state`, `ci-autofix-ledger.json` and `ci-autofix.lock`. The tick no longer reads or writes them.

## Supersedes

- [ADR-0099](0099-unattended-ci-failure-autofix.md)

## References

- `bin/bug-pipeline-tick`
- `bin/pr-cycle`
- `bin/pr-cycle-tick`
- `tools/postplan-harness/harness/cifix.py`
- `bin/test-bug-pipeline-tick` pins that a tick makes no red-PR scan and writes no CI log.
