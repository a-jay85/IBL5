---
description: A plan can ask automouse for a 60 to 180 minute implementation phase with impl_minutes, and bin/long-job runs a detached command that later attempts re-attach to.
last_verified: 2026-12-10
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0340: Per-plan implementation cap and detached long jobs for automouse

**Status:** Accepted
**Date:** 2026-12-10
**Deciders:** post-plan harness (auto-draft)

## Context

`bin/automouse/run` capped every implementation phase at one hour, and one foreground Bash call lasts at most 10 minutes. A JSB VM recording can need more than both. The agent could not move such a job to the background, because a headless session kills its background shells when it ends. `bin/automouse/prompt-impl` told the agent to split long commands per suite, which does not work for one recording.

`bin/adr-check` flagged three new scripts: `bin/long-job`, `bin/test-long-job` and `bin/test-automouse-impl-minutes`. The first runs the long command. The other two test it and the parser for the new plan field.

## Decision

Automouse supports long plans through a frontmatter field and a job runner.

1. A plan may set `impl_minutes:` in its line-1 frontmatter to a whole number from 60 to 180. `bin/lib/plan-impl-minutes` parses it, and an absent field means 60. Gate `[IM]` in `bin/check-plan` fails any other value. If a bad value still reaches the runner, the runner logs it and uses the one-hour cap.
2. The runner uses the plan's own cap, up to `MAX_IMPL_SECS_LONG` (10800 seconds). `LOCK_TTL_SECS` rises to 18000 so the claim lock covers the longest implementation phase, post-plan and 30 minutes of overhead.
3. When a run has less time left than a long plan's cap, the runner moves that plan to the front of the queue for the next run. It counts no attempt. A plan at the default cap, a plan with a handoff file, and a resumed usage-paused plan are never deferred.
4. `bin/long-job start <name> -- <cmd>` runs a command in its own session, so the command outlives the shell that started it. `bin/long-job wait <name>` blocks for 9 minutes by default and 570 seconds at most. It exits 75 while the job runs, and with the job's own code once the job ends. The records live in `~/.cache/ibl5-long-jobs`. The pid record includes the process start time, so a reused pid is never taken for the job.
5. The agent names each job after the plan slug. If the job is still running at 90% of the budget, the agent stops with no handoff. The runner checks `bin/long-job running <slug>` and refunds the attempt under the existing limit of two refunds per plan. The next attempt re-attaches to the job.

## Alternatives Considered

- **Raise the one-hour cap for every plan.** This needs no new field. Rejected because a stuck ordinary plan could then take three hours from the rest of the queue.
- **Use background Bash for the long command.** Rejected because the headless session kills background shells five seconds after the agent stops making foreground calls.
- **Split the job into pieces under 10 minutes.** This works for test suites. Rejected for a VM recording because the pieces lose its result.
- **Start a long plan with whatever time is left.** Rejected because the runner would kill the session partway through and use up one of the plan's refunds.

## Consequences

- Positive: a plan can run a job of up to three hours with no owner step, and a job that outlives one attempt keeps its progress.
- Positive: ordinary plans keep the one-hour cap.
- Negative: a 180-minute plan plus a full post-plan phase takes 270 of a run's 285 minutes, so few other plans ship that night.
- Negative: a crashed plan's lock can now stay for five hours before the runner steals it. It was three.
- Negative: `bin/long-job` has no time limit and no stop command, so someone must kill a runaway job by its pid.
- Negative: the refund depends on the agent using the plan slug as the job name. Under another name, the runner counts the stop as a real attempt.

## References

- `bin/long-job`
- `bin/lib/plan-impl-minutes`
- `bin/automouse/run`
- `bin/automouse/prompt-impl`
- `bin/check-plan`
- `bin/test-long-job`
- `bin/test-automouse-impl-minutes`
- `bin/test-automouse-impl-cap-timeout`
- `bin/test-automouse-postplan-disposition`
- `bin/test-automouse-single`
- `.claude/rules/automouse-workflow.md`
