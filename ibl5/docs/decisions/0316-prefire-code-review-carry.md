---
description: The implementation session runs post-plan's code reviewer from the main checkout through bin/lib/prefire-verify --stage review, and post-plan carries that review only when an exact key matches, then posts the findings itself. Any doubt runs the full review.
last_verified: 2026-12-02
---

# ADR-0316: Run post-plan's code review before the fire and carry it only on an exact match

**Status:** Accepted
**Date:** 2026-12-02
**Deciders:** ajaynicolas
Related: ADR-0092 (post-plan pins the main-checkout harness), ADR-0249 (prefire-verify stages)

## Context

Post-plan's in-run review finds real defects in gate and harness scripts, and its fixers may not edit those paths. The implementation session may edit them, but it has no review step before it fires. Findings therefore arrive after the only actor who can fix them has stopped, and some PRs loop.

## Decision

The implementation session runs post-plan's reviewer from the main checkout through `bin/lib/prefire-verify --stage review` and fixes what it agrees with. Post-plan carries that review only when the diff patch-id, plan hash, review-code version, depth, root-cause coverage, branch and non-stacked state all match, then posts the findings itself. Any doubt runs the full review. No fixer gains a new editable path.

The stage runs `tools/postplan-harness/runner.py --mode prefire-review` from the main checkout with a recording GitHub adapter, so nothing posts. It has no PR body, so it always reviews at deep depth, and a deep record satisfies a standard or a deep post-plan run. It is outside `all` and refused at `--fire-point`, so the fire gate in `bin/post-plan-now` is unchanged.

## Equivalence key

`tools/postplan-harness/harness/prefire_review.py` owns the record and its key. Post-plan carries the record only when all of these hold:

- The branch and slug equal the run's branch, and the branch is not stacked on an open parent.
- The diff patch-id equals the patch-id of the diff post-plan is about to review. The stage reviews a commit of the dirty tree built in a temp index, so post-plan's Phase 2 commit of the same tree gives the same patch-id. Any edit after the review changes it.
- The plan hash matches, and the run is not plan-blind.
- `review_version` matches. Post-plan's reader recomputes it from main-checkout sources, so a branch that edits `review.py` cannot produce a matching record through the stage.
- The record's depth is the run's depth or deeper.
- When the post-plan title is `fix:`, the record ran agent A's root-cause check. The stage adds that check when the branch name holds a `fix` word.

A review-cache hit or an interdiff from an earlier post-plan run wins over the carry, because those findings are already posted. A carry posts the record's findings through `ReviewPhase.post_results`, the same code a fresh review uses. A posting failure ends the run FAILED and keeps the record.

## Forgery limit

A session with shell access can still hand-write a JSON file into `out/state/`, and no check stops that. This is the same trust level as `prefire-verify` pass records. Every carry is visible through the `prefire-carry:` audit line and the `prefire_carry` result field. All other arming conditions and the second reviewer still run.

## Alternatives Considered

- A step inside `bin/post-plan-now`. Rejected because it runs after the implementer is done, so gate-path findings could no longer be fixed.
- A skill-only step. Rejected because nothing would write the record mechanically.
- Reuse the review-cache record with an origin field. Rejected because a review-cache hit assumes its findings are already on the PR and posts nothing. Sharing one file would put that posted or unposted split behind a flag in every cache reader. The new file reuses only the arm shape.
- Replay recorded LLM output through `run()`. Rejected because it would re-run the two verifiers and depend on prompt bytes that differ before the fire. Extracting `post_results` costs one review-cache cold start.
- A new `bin/` script. Rejected under the extend-before-add bar. The stage reuses the dispatcher and the main-checkout `$GATE` call that Step 6.9 already uses.
- `git add -N` on the real index. Rejected because the temp index leaves the worktree's index, HEAD and refs untouched.
- Port `review_base()` to the pre-fire side. Rejected because a stacked PR reviews against a parent SHA that can move before post-plan runs. Stacked branches decline and keep the full review.
- Force the root-cause check onto every PR. Rejected because it tells the reviewer a feature PR is a bug fix.

## Consequences

- Positive: the implementation session sees gate-path findings while it can still fix them.
- Positive: a matching record saves post-plan one full review.
- Negative: a deep review longer than 570 s exits 3 with no record, and post-plan reviews in full.
- Negative: a `fix:` PR on a branch with no `fix` word declines the carry.
- Negative: the PR title and body text in the prompt differ between the two reviews. That residual is accepted.

## References

- `bin/lib/prefire-verify` (the `review` stage)
- `bin/automouse/prompt-impl` (`### Pre-fire code review (last)`)
- `tools/postplan-harness/harness/prefire_review.py`
- `tools/postplan-harness/runner.py` (`_prefire_carry`, `_run_prefire_review`)
- `tools/postplan-harness/harness/review.py` (`ReviewPhase.post_results`)
- `.claude/rules/workflow-continuity-prefire.md` § Pre-fire code review
- `tools/postplan-harness/README.md` (Pre-fire review carry)
