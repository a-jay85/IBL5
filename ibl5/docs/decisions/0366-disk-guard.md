---
description: A launchd job checks the Mac's free disk every 30 seconds, stops throwaway Docker containers below 20 GB free, and messages the owner.
last_verified: 2026-12-22
---

# ADR-0366: Stop throwaway Docker jobs when the disk runs low

**Status:** Accepted
**Date:** 2026-12-21

## Context

On 2026-12-21 a headless plan run copied all of `ibl5/`, including its 62 GB backups folder, into a throwaway container. Free space fell below 1 GB in under four minutes and Docker's VM stopped. The Mac panicked ten minutes later, after Docker restarted. The panic report says memory ran out. Nobody has shown that the full disk caused it.

The disk had room when the copy began, so a check at command start would have passed. The existing low-disk checks in `bin/wt-gc-tick` and the parity loop do not stop containers.

## Decision

Add `bin/disk-guard` and run it from launchd every 30 seconds (`com.ibl5.disk-guard`, installed from the main checkout only).

- **Limit.** It acts below 20 GB free. The copy wrote about 0.28 GB per second, so 20 GB lasts about 70 seconds, or two checks.
- **What it stops.** Running containers started with `--rm` that have no Docker Compose project. Sites belong to a Compose project. The CI runner was not started with `--rm`. Both stay up.
- **Messages.** Each stop sends one message to the #dev channel. With nothing to stop, it sends at most one message an hour. A failed stop and a Docker that does not answer each have their own hourly limit, so an earlier message of another kind never hides the first one. A message that fails to send is kept. The wait before the next try starts at 1 minute and doubles up to 15, because `bin/discord-dm` logs the full text of every failed send.
- **Time limits.** Each Docker and message call is killed with SIGKILL at its limit. The `docker` command ignores SIGALRM.
- **Full disk.** If the lock or message files cannot be written, the check still runs and sends its message directly. `bin/discord-dm` builds the message without a temp file, so a full disk does not block it. If Discord is unreachable in that same run, the message is lost and only the job log, if it can still be written, has it. With no way to record the last message, it sends failure and nothing-to-stop messages in one run out of every 10 minutes.
- **Fail closed.** If the free space cannot be read, it stops nothing and exits 1.

## The backups folder itself

The owner's yes on 2026-12-21 covered two changes: this guard, and moving the backups folder out of `ibl5/`. This PR ships only the guard.

- **Compose half: shipped.** [PR #4982](https://github.com/a-jay85/IBL5/pull/4982) merged on 2026-12-21. It changed `docker-compose.yml` and `bin/phase-snapshot-pull` so they work when the backups folder is a link.
- **The move: scheduled.** As of 2026-12-22 the backups folder is still a real folder inside `ibl5/` in the main checkout, so a script can still copy it. The launchd job `com.ibl5.backups-move` does the move. It is loaded on the owner's Mac and runs `~/claude-plans/_scripts/backups-move/move.sh` every 5 minutes. That script lives outside this repo. It waits until no test, plan run or database sync is running. Then it moves the folder to `~/ibl5-backups`, leaves a link, restarts the containers and checks that they can read the files. It puts the folder back if a check fails, messages the owner, and turns itself off.

## Alternatives Considered

- **A command hook that denies copying `backups`.** It would stop the copy before it starts. Rejected as the main defense because a script can copy the folder without naming it.
- **A check at command start.** Simpler, with no timer. Rejected because the disk was fine when this copy started.
- **Extending `bin/wt-gc-tick`.** No new job. Rejected because that sweep runs hourly and can take minutes.

## Consequences

- Positive: a runaway container copy ends before the disk fills, unless it writes faster than about 0.6 GB per second.
- Negative: a harmless `--rm` job is also stopped when something else has filled the disk.
- Negative: a copy outside Docker only triggers a message.
- Negative: the job installs through `bin/post-merge-steps/disk-guard-install`, and `bin/launchd-health-check` alerts until that step runs.

## References

- `bin/disk-guard`
- `bin/test-disk-guard`
- `bin/post-merge-steps/disk-guard-install`
- `bin/lib/tick-guards.sh`
- [PR #4982](https://github.com/a-jay85/IBL5/pull/4982)
