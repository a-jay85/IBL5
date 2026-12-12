---
description: A launchd job reads Discord #errors and hands each problem to a full-power headless claude -p session, behind data fencing and a context-key allowlist.
last_verified: 2026-12-09
---

# ADR-0337: Hand #errors posts to a headless session

**Status:** Accepted
**Date:** 2026-12-09

## Context

The owner copied posts from the Discord #errors channel and pasted them to Claude to get them fixed. The channel mixes PHP errors, post-plan failures and CI failures, and nobody watches it at night. The work needed a reader that runs without the owner.

## Decision

launchd runs `bin/errors-watch` every 180 s, and the watcher starts `claude -p` for one problem at a time. We chose launchd over a T3 scheduled task. The session gets full power through `--dangerously-skip-permissions`, the same as the owner pasting the post. Two limits cover the untrusted text. `bin/lib/errors_intake.py` passes only allowlisted context keys out of a PHP error embed, and the prompt fences all post text between markers that carry a random nonce. The watcher sends `usage-gate:` posts to the owner and starts no session for them. The usage-gate ban in [ADR-0327](0327-alert-fix-first.md) covers the `bin/alert-fix` opt-in only.

## Alternatives Considered

- **A T3 webhook task.** It gives a nicer thread, but it silently waits when T3 is closed. `claude -p` runs with T3 closed, and its session id plus the saved output give a resumable thread and a log.
- **Extend `bin/alert-fix`.** One opted-in sender calls it inline, and it fences its fixer with an allowed-tools list and a deny list. The watcher reads a channel, has a different trigger and runs unfenced sessions. Folding it in would give `bin/alert-fix` a second job.
- **A fenced allowlist for the handler session.** Rejected because the handler does the same work a pasted post gets, across worktrees, Docker and `bin/post-plan-now`.

## Consequences

- Positive: a post gets worked on without the owner copying it.
- Positive: the owner hears about every run, and about posts the watcher cannot hand off.
- Negative: anyone who can post through the known webhook reaches a full-power session. The fence is an instruction to the model, so it can fail.
- Negative: the prompt alone forbids merging, approving and posting to Discord. No permission rule in the session enforces it.
- Negative: sessions spend Claude usage. The watcher caps them at 1 at a time and 8 per day.

## References

- `bin/errors-watch`
- `bin/errors-watch-setup`
- `bin/lib/errors_intake.py`
- `bin/lib/errors-handler-prompt.txt`
- `bin/test-errors-watch`
- `.claude/rules/errors-watch.md`
- [ADR-0327](0327-alert-fix-first.md)
