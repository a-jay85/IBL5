---
description: A Claude cloud session writes code, runs tests and opens a PR, and the laptop keeps review, merge and cleanup.
last_verified: 2026-12-22
---

# ADR-0362: Cloud sessions write and test code, and the laptop ships it

**Status:** Accepted
**Date:** 2026-12-20
**Deciders:** automouse implementation of the `cloud-session-setup` plan

## Context

The repo workflow assumes the owner's laptop. Work happens in a git worktree, post-plan runs under launchd, and Docker is already running. A Claude cloud session has none of these. It gets one fresh clone on Linux, its GitHub proxy refuses GraphQL, and nothing starts Docker for it.

The harness sets `CLAUDE_CODE_REMOTE=true` in a cloud session.

## Decision

A cloud session writes code, runs tests and opens a PR. The laptop keeps review, merge and cleanup.

- **Rule exception.** `.claude/rules/workflow-continuity.md` drops its worktree and post-plan rules when `CLAUDE_CODE_REMOTE=true`, and points at `ibl5/docs/CLOUD_SESSIONS.md`. The exception keys on that variable alone.
- **Laptop unchanged.** When the variable is unset, empty or any other value, every hook gives the same verdict as before and the start command does nothing.
- **Merge path unchanged.** A cloud PR still waits for the required checks and the review marker before it can merge.
- **Database tests.** `bin/cloud-session` starts Docker, loads the test schema and runs PHPUnit in a container.
- **GitHub calls.** `bin/cloud/gh` serves `pr list`, `pr view` and `pr create` through REST and refuses the rest.
- **Safety hooks.** `.claude/hooks/cloud/` holds copies of two laptop hooks, and `bin/cloud-hooks-sync` reports drift between the two.

## Alternatives Considered

- **Keep all work on the laptop.** Rejected because: the owner cannot hand off work when the laptop is asleep or full.
- **Run post-plan in the cloud.** Rejected because: post-plan depends on launchd, worktrees and GraphQL calls that the cloud does not offer.
- **Read the laptop hooks from the repo.** Rejected because: the laptop hooks cover every project on the machine, so their home stays `~/.claude/hooks/`.

## Consequences

- Positive: the owner can start a change from a phone and review the PR later.
- Negative: the two hook copies can fall behind the laptop originals until someone runs `bin/cloud-hooks-sync --update`.
- Negative: PHPStan and E2E run only in CI for a cloud session, so it learns of those failures later.
- Negative: the `gh` stand-in covers three `pr` verbs, and any other step waits for the laptop.

## References

- `ibl5/docs/CLOUD_SESSIONS.md`
- `bin/cloud-session`
- `bin/cloud/gh`
- `bin/cloud-hooks-sync`
- `.claude/hooks/cloud/bash-guard.sh`
- `.claude/hooks/cloud/output-guard.sh`
- `.claude/settings.json`
- `bin/test-cloud-session`
- `bin/test-cloud-gh`

## Addendum 2026-12-22: sending a queued plan

`bin/cloud-build` starts a cloud session for a queued plan through a saved task's API trigger. The laptop still runs post-plan on the PR, and the merge path stays as it was.

- The script parks the plan in `skipped/` with a `.cloud` sidecar before it sends, so automouse cannot build the same plan.
- An unclear answer to the send keeps the plan parked. The script never sends it again, because the trigger has no idempotency key.
- The fire URL and token live in one owner-only file outside the repo.

Rejected: the macOS Keychain for the credentials, because the tests run on Linux CI.

Rejected: polling from a cloud or T3 scheduled task, because the wait must not call a model.
