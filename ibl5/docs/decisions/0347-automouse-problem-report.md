---
description: An automouse impl or judge session reports a broken environment or a broken task in a small versioned file; the runner alone decides whether that refunds the attempt, counts it, or holds the plan for the owner.
last_verified: 2026-12-14
---

# ADR-0347: A problem-report channel for automouse impl and judge runs

**Status:** Accepted
**Date:** 2026-12-13

## Context

An automouse impl or judge session had no way to tell the runner that its environment or its task was broken. The runner inferred the cause from exit speed, log lines and sentinel files. A session that found Docker down or a plan that named a missing function could only stop, and the runner usually counted that as a failed attempt. A broken task was then retried up to three times with the same result.

## Decision

The session writes a report file and stops. `bin/automouse/run` classifies it and routes it.

**Format v1.** Line 1 is `automouse-problem-report: v1`. Line 2 is `kind: env` or `kind: task`. Line 3 is `reason:` followed by text. Evidence follows in any form. The classifier matches whole lines, so a prose mention of the header never counts.

**Paths.** The impl session writes `queue/<plan>.problem`. The judge writes `queue/<plan>.judge-problem`. The runner deletes each file before its own spawn, keeps an evidence copy in `reports/`, and sweeps files whose plan has left the queue.

**Impl routes.** The first matching row wins. Every route except `none` removes the handoff.

| Condition | Route | Effect |
|-----------|-------|--------|
| No valid report | `none` | Today's handling |
| Plan already left the queue | `disposed` | The disposition stands |
| Plan-defect sentinel | `plan-defect` | The existing plan-defect stop |
| `kind: task` | `task-hold` | Move to `skipped/`, DM the owner |
| Handoff beside an env report | `contradiction` | Count a failed attempt |
| `wt-fail` sentinel | `wt-fail` | The existing wt-fail handling |
| Env report under the cap | `env-refund` | Refund, defer the plan, keep running |
| Env report at the cap | `env-burn` | Count a failed attempt |

**Judge routes.** A plan passes only on a pass verdict with no valid report. A `blocked` verdict with an env report under the cap refunds the attempt, keeps the handoff and stops the run. A missing verdict still goes through the existing environmental check first. Every other outcome holds the plan.

**Cap.** Each plan gets 2 env refunds, counted in `queue/<plan>.env-reports`. The runner counts them because a model that decides it is blocked cannot be trusted to count how often it has said so. A successful impl run clears the count. A kept handoff skips the impl, so judge reports from several nights add up.

**The `blocked` verdict.** `bin/automouse/prompt-judge` may end with `JUDGE_VERDICT: blocked` after it writes a report. It never reads as a pass.

**Skip fixer.** A task hold writes the exact line `automouse-hold: task-report` into its skipped report. `launch_skip_fixers` leaves any report with that line to the owner.

**Fallback.** A missing, unreadable or malformed report changes nothing. A report can refund an attempt, count it, or hold a plan. It can never produce a handoff, a pass or an armed PR.

## Alternatives Considered

- **Parse the final message for a marker.** The runner would read a line from the session transcript. Rejected because: a file has one writer and one reader, and a prose mention cannot classify.
- **Let the session count its own refunds.** Rejected because: the runner already holds the cap-refund reader and writer, and it does not depend on model compliance.
- **Teach the skip fixer to recognize task holds.** Rejected because: the launcher can skip the report with one check, and the fixer and classifier stay unchanged.

## Consequences

- Positive: a broken environment no longer uses up a plan's attempts, up to the cap.
- Positive: a broken task reaches the owner after one attempt, with the evidence.
- Negative: a session can claim a broken environment when its own diff is at fault. The cap limits that to 2 free attempts per plan.
- Negative: CI runs only the function and contract cases. The run-loop cases run on macOS.

## References

- `bin/automouse/run`
- `bin/automouse/prompt-impl`
- `bin/automouse/prompt-judge`
- `bin/test-automouse-env-breaker`
- `ibl5/docs/decisions/0221-runner-opus-judge-for-manual-rows.md`
- `ibl5/docs/decisions/0299-automouse-skip-fixer.md`

## Addendum 2026-12-14: bounded refunds for a pre-fire check that could not run

`bin/lib/prefire-verify` exits 5 when a check could not run. Two sources produce it. A matrix row exits 124, 126 or 127. A mutation run has failing rows that are all UNDECIDED, or that failed on clean code with exit 126 or 127.

`bin/post-plan-now` maps gate exits 3 and 5 to exit 10. For exit 5 it also prints a `PREFIRE-COULD-NOT-RUN` line.

Automouse refunds a marked exit 10 up to `PREFIRE_REFUND_LIMIT=2` times per plan and counts the grants in `queue/<plan>.prefire-refunds`. It defers the plan for the rest of the run and claims the next one. After the second refund, the runner counts the attempt, so `MAX_ATTEMPTS` can retire the plan. An exit 10 with no marker still refunds the attempt and stops the run.

These stay exit 9: a red matrix row, a red test harness, a 127 hidden by a pipeline, a curl to a stopped stack, and a row that reads a `/tmp` file no row wrote. Their exit codes look the same as a real regression.

Two other callers read the marker too. `bin/automouse/skip-fixer` posts the failing check and records `failed`. An exit 10 with no marker still posts the Docker or DB cause and records `c`. `bin/post-plan-fleet` reports a marked exit 10 as `prefire-could-not-run:<check>`, and `bin/pr-cycle-tick` counts that as the PR's one rescue. An unmarked exit 10 stays `prefire-env:<check>`, which takes a strike.
