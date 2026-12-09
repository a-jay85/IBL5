---
description: Post-plan arms auto-merge only after /pr-review writes a trusted pr-review-done marker for the PR's current tree. The /pr-review runner tail arms the PR once the review ends, and an unanchored important finding or a degraded review holds it.
last_verified: 2026-12-08
---

# ADR-0332: Arming waits for /pr-review

**Status:** Accepted
**Date:** 2026-12-08

## Context

Post-plan armed auto-merge as soon as the slim review seat (ADR-0328) passed. The full /pr-review ran on its own clock after that, so green CI could merge a PR before the review posted. PR [#4601](https://github.com/a-jay85/IBL5/pull/4601) merged 11 minutes before its review finished. PRs [#4626](https://github.com/a-jay85/IBL5/pull/4626) and [#4612](https://github.com/a-jay85/IBL5/pull/4612) beat their reviews by seconds and by minutes. PR [#4621](https://github.com/a-jay85/IBL5/pull/4621) carried an important finding that no diff line could anchor, so nothing blocked the merge. PR [#4627](https://github.com/a-jay85/IBL5/pull/4627) was reviewed and nothing was posted, which left no record that the review ran.

## Decision

/pr-review writes one issue comment per review, `<!-- pr-review-done: v1 tree=<40-hex> important=N unanchored=M degraded=0|1 -->`. The tree is the PR head's `HEAD^{tree}`, so a rebase that keeps the tree keeps the marker. Only comments by an OWNER, MEMBER or COLLABORATOR count. `tools/postplan-harness/harness/review_done.py` holds the grammar and the reader.

Two writers post it. `bin/lib/post-review-findings.sh` writes it when /pr-review posts findings or a summary. When /pr-review posts nothing, `_review_done_settle` in `tools/postplan-harness/runner.py` writes a fallback marker for the head the runner snapshotted before the review started. A zero exit writes `0 0 0`. Any other exit writes `degraded=1`, and so does a skip that trusted an older head-keyed review.

`_arm_open_pr`, the one gate every arm site shares, checks the marker after the slim hold and the verdict check. With no marker for the current tree, it disarms quietly and waits. It sets no held mark and sends no DM. A marker with `unanchored` above 0 or `degraded=1` holds the PR through `_decline_arm`. A clean marker lets the arm go ahead. An adapter that cannot read markers, such as the replay adapter, arms as before.

The tail of `bin/pr-review-now`'s runner calls `runner.py --review-done-settle` on every exit path, including the skip and timeout paths. Settle writes the fallback marker when one is needed, then arms, keeps waiting, or disarms through `_arm_open_pr`. It returns `SKIP` for a PR with no post-plan sticky, so Dependabot, hand PRs and the ADR-0223 hotfix lane merge as before. The runner's existing DM carries the result as an `arm:` line, so each PR gets one DM. `.claude/review-shared/scripts/review-owed.sh` reads the marker first, so a head move that keeps the tree reports `REVIEW-CURRENT`, and a tree change fires a fresh review. It counts only a `degraded=0` marker. A `degraded=1` marker still holds the PR, but the next post-plan or pr-cycle run fires the review again, since a timeout or usage limit is transient.

A failed marker post inside the /pr-review session returns 1 from the posting helper and touches `/tmp/pr-review-now-<PR>.done-failed`. The runner reads that file after claude exits and settles the run as degraded, because a helper's return code never reaches the `claude -p` exit code. A missing record therefore holds the PR. It never yields a clean fallback marker.

The change only adds holds, as ADR-0239 requires. Each new branch returns false, holds, or defers to the checks that ran before. The one new arming caller, `_review_done_settle`, arms only through `_arm_open_pr`, which runs the slim hold and the verdict check again.

## Alternatives Considered

- **Required status check.** /pr-review would write a check that branch protection requires. Rejected because it needs a branch-protection edit outside the repo, and every Dependabot, hand and hotfix PR would need a skip writer.
- **Arm from `bin/settle-pr-status`.** Rejected because it is a CI status writer with 15-minute latency and no knowledge of review state.
- **Sticky line or review body.** Rejected because post-plan rewrites the sticky, and a review body is invisible to the issue-comments API the trust filter reads.
- **Head-SHA or patch-id key.** Rejected because a head key breaks on rebase, the failure the `reviewed-head` marker has today.
- **Skill step for the fallback.** Rejected because an LLM step can be skipped on exactly the silent paths the fallback covers.
- **Gate at each arm site.** Rejected because one check inside `_arm_open_pr` covers all six callers and leaves the arming drift test's set unchanged.

## Consequences

- Positive: no PR with a post-plan sticky merges before /pr-review finishes on its current tree.
- Positive: an important finding that no diff line carries now holds the PR.
- Negative: a harness rebase or CI-fix push that changes the tree makes the PR wait for a fresh review. The next post-plan run fires it.
- Negative: a runner that launchd kills before its tail writes nothing. The PR then waits unarmed with no DM until `bin/pr-review-now <N>` or the next post-plan run fires again.
- Negative: each review adds one issue comment.

## References

- `tools/postplan-harness/harness/review_done.py`
- `tools/postplan-harness/runner.py`
- `bin/pr-review-now`
- `bin/lib/post-review-findings.sh`
- `.claude/review-shared/scripts/review-owed.sh`
- `tools/postplan-harness/tests/test_review_done.py`
- [ADR-0239](0239-reviewer-arming-holds-add-only.md), [ADR-0323](0323-ci-decides-merges.md), [ADR-0328](0328-slim-pr-reviewer.md)
