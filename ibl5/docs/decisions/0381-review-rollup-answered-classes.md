---
description: An important /pr-review finding that repeats a bug class this PR already answered in two earlier rounds becomes a reply on the earlier thread and leaves the important count.
last_verified: 2026-12-28
---

# ADR-0381: Roll up repeated review findings that the PR already answered

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** automouse implementation run, from the plan for backlog issue 2754

## Context

PR 5101 took six fix rounds and PR 5076 took eleven. Most of the later findings were new corner cases of a few classes that earlier rounds had already raised on the same file. `/pr-review` read the diff fresh each time and had no record of the earlier threads or their answers. Each repeat posted as `important`, and one `important` finding holds the PR.

## Decision

`/pr-review` Step 2 collects the PR's earlier trusted threads with `prf_review_history`. Step 4 may add a `rollup` object to an `important` finding, with `earlier_fix_broken: false` and a quote from an earlier answer. The skill only proposes. `post_review_findings` reads the threads from GitHub again and decides in `PRF_JQ_ROLLUP`. It rolls the finding up only when every one of these holds:

- The review title is `Code review`, and the finding's label is `important`.
- The history read is complete: at most 100 threads, and at most 50 comments on each.
- `earlier_fix_broken` is exactly `false`.
- The finding has a bug class, and every other instance it lists is in the same file.
- At least two earlier `important` threads have the same path and the exact same class, and they come from two different reviews.
- Every one of those threads is resolved and has a trusted answer that opens with `Fixed in <sha>` or `Deferred to a-jay85/IBL5-backlog#N`.
- The quote has at least 20 characters and appears in one of those answers. The sha of a `Fixed in` answer does not count.

A rolled-up finding becomes a reply on the newest of those threads and leaves the `important=` count in the `pr-review-done` marker. The finding opens no review thread, so no unresolved thread blocks the merge. When a check fails, the history cannot be read, or the reply does not post, the finding posts as `important`.

The roll-up runs first and handles earlier threads that are answered. The duplicate split from PR 5200 runs next and handles threads that are still open.

Two questions stay with the model: whether the finding shows that an earlier fix is broken, and whether two findings are the same kind of mistake. The reply prints the quoted answer, so a reader can check the first one.

## Alternatives Considered

- Let the skill relabel a repeat as `nit`. Rejected because: no test could check that choice, and nothing would record why the label changed.
- Match any class on the same file, or skip unanswered threads. Rejected because: a new defect in a busy file would leave the count more easily.
- Give the earlier threads to the review agents. Rejected because: the agents should judge the diff without knowing what earlier rounds said.
- Trust the thread ids and round count from the skill. Rejected because: the code can read both from GitHub, so a wrong claim cannot pass.

## Consequences

- Positive: a repeat that the PR already answered no longer holds the PR, and the finding stays visible on its thread.
- Positive: every doubtful case posts as it did before, and the `rollup` group in `bin/test-post-review-findings` tests each one.
- Negative: a wrong "not broken" answer from the model can leave a real defect without an open thread to hold the merge. No check settles that. The slim review seat, the required CI checks and the note on the thread remain.
- Negative: the rule may rarely fire. A replay over 93 real `important` threads from 32 PRs, with the model's question always answered "not broken", rolled up none. No class on PR 5101 or PR 5076 repeated in three reviews, and 47 of their 83 `important` threads had no recognized answer. Step 4 now tells the reviewer to reuse the class names of resolved threads, which should make repeats match.
- Negative: a repeat in another file, a similar class name and a security-audit finding never roll up.

## References

- `bin/lib/post-review-findings.sh`: `prf_review_history`, `PRF_JQ_ROLLUP` and `post_review_findings`.
- `bin/test-post-review-findings`: the `rollup` test group.
- `.claude/skills/pr-review/SKILL.md`: Steps 2 and 4.
- `.claude/review-shared/_posting-procedure.md`: the two reply openings the history reads.
- `ibl5/docs/decisions/0328-slim-pr-reviewer.md`: arming needs the slim review seat.
- `ibl5/docs/decisions/0332-arm-waits-for-pr-review.md`: arming waits for the done marker.
