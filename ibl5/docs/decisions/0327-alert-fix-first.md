---
description: Decision to let a headless Claude try to fix an owner alert before the owner sees it, behind a fixed allowlist, a runner-side check and a fail-open dispatcher.
last_verified: 2026-12-06
---

# ADR-0327: Try a Claude fix before an owner alert

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** Owner

## Context

`bin/wt-gc-tick` pages the owner when a worktree holds unpushed commits on an open PR, a problem Claude can often repair. The owner then does by hand what a session could have done. An auto-fixer also risks the opposite harm: a fixer loop that spams, a fixer that merges or pushes something unsafe, or a bug that swallows the alert.

## Decision

A new dispatcher, `bin/alert-fix`, sits in front of `bin/discord-dm` for senders that opt in. It starts a headless Claude on a fixed recipe, checks the result itself, and sends one of three things: a note to #notices when the runner's own check confirms the fix, the original alert plus what Claude tried when it did not, or the original alert at once when the alert needs a decision or Claude cannot run. Every failure inside the dispatcher sends the original alert plainly. The fixer runs with a per-recipe `--allowedTools` list, a fixed deny list and only the project settings (`--setting-sources project`, since an allow list adds to the user's own allows), in a launchd job that a reaper covers, under a per-identity lock, backoff and a daily cap. `bin/discord-dm --notice` posts to a new notices webhook.

## Alternatives Considered

- **Fixer inside each sender.** Rejected because: the lock, backoff, cap and fail-open logic would be copied into every sender and drift.
- **Trust the fixer's own FIXED claim.** Rejected because: a wrong claim would silence a real alert. The runner runs a recipe check and a claim that fails it counts as not fixed.
- **Skip permissions in the fixer.** Rejected because: the allowlist plus deny list is the fence. `bin/check-claude-cli-invocation` blocks the skip flag.

## Consequences

- Positive: the owner sees an alert only after Claude failed or declined to fix it.
- Positive: a lost alert is not possible by design, because the pending record exists before the spawn and a reaper delivers a lost run.
- Negative: each recipe needs a hand-built allowlist and check, and a wrong recipe grants Claude real tools.
- Negative: a failed fix delays the alert by up to the fixer timeout of 30 minutes.

## References

- `bin/alert-fix`
- `bin/lib/alert-fix-recipes.sh`
- `bin/test-alert-fix`
- `bin/discord-dm`
- `.claude/rules/alert-fix.md`
