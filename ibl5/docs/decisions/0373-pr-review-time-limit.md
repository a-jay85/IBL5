---
description: A PreToolUse hook keeps a headless /pr-review inside its 1-hour limit. It denies whole test suites and stops reviewer tool calls after 35 minutes.
last_verified: 2026-12-22
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0373: Stop headless PR reviewers at 35 minutes with a hook

**Status:** Accepted
**Date:** 2026-12-22
**Deciders:** post-plan harness (auto-draft)

## Context

`bin/pr-review-now` runs `/pr-review` in a headless session and kills it after 3600 seconds. The parent session scores and posts the findings only after its reviewers report, so a slow reviewer can use up the hour before anything posts. Reviewers could also run whole test suites, which CI already runs on every PR. Auto-merge waits for the review's done marker (ADR-0332), so a killed review also affects whether the PR can merge.

`bin/adr-check` flagged `bin/test-review-time-guard` as a new developer script of at least 50 lines. That script tests the new hook and the time limits described here.

## Decision

`bin/lib/review-time-guard.py` enforces the review's time limits as a PreToolUse hook on every tool, wired in `.claude/settings.json`. `bin/pr-review-now` turns it on by exporting `IBL5_REVIEW_START_EPOCH` and `IBL5_REVIEW_CUTOFF_SECS`, and the hook does nothing in a session without them. It denies two things:

- **Whole test suites.** The deny covers the parent and every reviewer. A named case, a filter or up to three test files may run.
- **Reviewer tool calls after 2100 seconds.** The deny message tells the reviewer to write its report and end it with a `Not checked:` line. The parent keeps its tools so it can score and post. The cutoff ends when the parent launches its scorer with the description `Score findings`, because every reviewer has reported by then.

The runner also sets `BASH_MAX_TIMEOUT_MS=300000`, which bounds a command that is already running at the cutoff. `.claude/skills/pr-review/SKILL.md` tells the parent to treat a cut-off report as final and to pass each `Not checked:` line to the posting helper in a file.

A review that reaches the cutoff does not clear the PR. The hook creates the file named by `PRF_CUT_SHORT_FLAG`, the posting helper then writes `degraded=1` in the done marker, and a degraded review may run again on the same head. `bin/test-review-time-guard` runs in CI and fails when the limits leave less than 720 seconds to score and post. That figure is the longest such step in 52 long reviews, as recorded in the test on 2026-12-22.

## Alternatives Considered

- **Raise the 3600-second limit.** Rejected because reviewers could still spend the added time on suites that CI runs, and auto-merge would wait longer for the review.
- **State the limits only in the skill.** Rejected because a prompt cannot stop a reviewer that ignores it or loses track of time. The skill text stays as the explanation, and the hook enforces it.
- **Add the checks to `bin/lib/hand-pr-create-guard.py`.** Rejected because that hook guards PR creation and runs only on Bash calls, while the cutoff must cover every tool. The new hook imports its shell parser, so the repo keeps one parser.
- **Stop the parent's tools at the cutoff too.** Rejected because the parent needs them to post the findings.

## Consequences

- Positive: the limits leave 480 seconds to spare after the cutoff, one capped command and the longest recorded score-and-post step.
- Negative: the suite guard reads command text, so an unusual command can still start a suite, and a rare narrow run can be refused. The 5-minute command cap and the 35-minute cutoff bound the first case. The refusal message names a form that works for the second.
- Positive: a reader of the posted review can see what each stopped reviewer did not check.
- Negative: a review that reaches the cutoff covers less of the PR, and the PR waits for another review.
- Negative: no Bash command in a headless review may run longer than 5 minutes, including the parent's own.
- Negative: the hook recognizes suites by command shape, so a suite started through an unknown wrapper still runs. The hook also lets the call through when it cannot read its input.
- Negative: an interactive `/pr-review` gets the skill's instructions but no enforcement.

## References

- `bin/lib/review-time-guard.py`: the hook.
- `bin/test-review-time-guard`: tests for the command shapes, the cutoff, the wiring and the time budget.
- `bin/pr-review-now`: sets the clock, the cutoff and the Bash cap.
- `bin/test-pr-review-now`: checks that the review session receives those values.
- `.claude/settings.json`: the hook wiring.
- `.claude/skills/pr-review/SKILL.md`: the instructions for reviewers and the parent.
- `.github/workflows/harness-legs.txt`: runs the new test in CI.
- `ibl5/docs/decisions/0332-arm-waits-for-pr-review.md`: why auto-merge waits for the review.
