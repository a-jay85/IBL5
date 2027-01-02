---
description: Post-plan arms auto-merge only after /pr-review writes a trusted pr-review-done marker for the PR's current tree. The /pr-review runner tail arms the PR once the review ends, and an unanchored important finding or a degraded review holds it.
last_verified: 2027-01-01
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

## Addendum 2026-12-10: All checks settled waits for /pr-review

- A green head stays `pending` on the required `All checks settled` status until a trusted `pr-review-done` marker covers the head's tree or its PR diff.
- The description starts with `REVIEW-WAIT:` when no review has run yet.
- The description starts with `REVIEW-HOLD:` when a review ran and holds, or when the marker cannot be read.
- This gate never posts `failure`.
- The marker has an optional `fp=` field. It is a fingerprint of the PR diff at three context lines (`-U3`), computed by `bin/lib/pr-diff-fingerprint.sh`.
- A rebase or master merge changes the tree and keeps the fingerprint, so the review still counts.
- Changed context lines change the fingerprint, so a line moved between different context lines needs a new review. Line numbers are not part of the fingerprint. A line moved between two places with the same three context lines on each side keeps it, and the old review still counts.
- Dependabot PRs are exempt. The gate judges them by the PR author the GitHub API reports.
- Hand-opened, hotfix and docs-stale-refresh PRs follow the same rule as any other PR.
- The `hotfix` label changes only line order in `bin/merge-line-select`. The starter runs /pr-review on any open non-draft PR once its checks go green.
- When that run ends without a marker on a PR that has no post-plan sticky, the settle call writes a `degraded=1` marker. This covers a run that skipped the PR as trivial, a failed marker post and a timeout. The PR then shows `REVIEW-HOLD:`, because no review read it. An unknown start head also writes `degraded=1`, on any PR.
- The Decision says settle returns `SKIP` for a PR with no post-plan sticky, so Dependabot, hand PRs and the ADR-0223 hotfix lane merge as before. Settle still never arms or disarms such a PR, so it keeps the arm state the owner set. Settle may now write the marker described above, and only Dependabot PRs merge without one.
- `bin/pr-review-now` re-dispatches the settle workflow when a review ends. The 15-minute sweep is the backstop.
- The post-plan arm gate and `.claude/review-shared/scripts/review-owed.sh` accept the fingerprint too.
- `bin/review-late-push-starter` runs from launchd every 300 seconds (label `com.ibl5.review-late-push-starter`). It starts `bin/pr-review-now` on a PR waiting at `REVIEW-WAIT:`, once per head.
- The starter skips drafts, Dependabot, fork PRs, PRs labeled `post-plan-running`, and `REVIEW-HOLD:`.
- The after-merge step `bin/post-merge-steps/review-late-push-starter-install` installs the job. It also re-settles every open non-draft PR once.
- A crashed review run whose tail never ran leaves a stamped PR at `REVIEW-WAIT:`. So does a run whose marker write or GitHub read failed. This is a known stall. Run `bin/pr-review-now <PR>`. Its settle call tries the write again, so the PR ends at a pass or at `REVIEW-HOLD:`.
- `REVIEW-HOLD:` clears only when a new review writes a passing marker. Run `bin/pr-review-now <PR>`. Push a new commit first if the run says the head was already reviewed.
- `gh pr merge --squash --auto` no longer merges a held PR.
- `bin/merge-line-select` passes over a PR waiting on review with reason `review-wait`. The post-plan CI watch ends as green on it.
- This adds these `bin/` files: `bin/lib/pr-diff-fingerprint.sh`, `bin/test-pr-diff-fingerprint`, `bin/review-late-push-starter`, `bin/test-review-late-push-starter`, `bin/post-merge-steps/review-late-push-starter-install`. No existing script owned these jobs.

## Addendum 2026-12-15: settle holds on the post-plan sticky

`review_gate` in `tools/postplan-harness/harness/review_done.py` now also reads the post-plan sticky. Its order is: marker wait, marker hold, sticky hold, pass. When the marker check passes and a trusted sticky's last `slim-review: v1` line has `important` above 0 or `degraded=1`, the required `All checks settled` status posts pending with `REVIEW-HOLD: post-plan review holds (N important finding(s))` or `REVIEW-HOLD: post-plan review holds (slim review degraded)`. A sticky whose slim line cannot be read holds with `REVIEW-HOLD: post-plan sticky unreadable`. Python `slim_held` ports `hp_slim_held` in `bin/lib/held-prs.sh`, and a test compares the two on 12 bodies.

The harness writes a key line, `<!-- sticky-fp: v1 tree=<40hex> fp=<40hex> -->`, next to the slim line. The tree is the head tree the review read. The fp is that head's diff fingerprint. A keyed sticky keeps holding while its tree equals the current tree, while its fp equals the current fp, or while the current fp is unknown. It stops holding only when both differ. By then the marker check has passed on the new code, so newer code with a clean marker clears the hold. A sticky with no key line holds on any tree.

A later review can also raise a hold on that newer code. Post-plan reviews the files it changed after a rebase, a CI fix or a thread fix. When that review raises the slim counts, the runner removes the key line from the sticky. The thread-fix review removes it even when the counts stay the same. The old key names older code, so keeping it would let a clean marker clear the new finding. The sticky then holds on any tree until a full post-plan run posts a new one. A run that declines on the counts it just posted keeps its key.

Every runner sticky write goes through `runner._write_sticky`. It writes, then runs `gh workflow run all-checks-settled.yml` for the PR, so a new sticky changes the status at once. A failed dispatch is logged, and the 15-minute sweep stays the backstop.

## Addendum 2026-12-16: /pr-review waits for green CI

Post-plan started /pr-review right after its verdict comment, and again after each CI-fix or thread-fix push. CI was often still running. In one week, 41 of 175 reviews ran on a head whose CI was red or turned red. Ten of those found nothing and were followed by another review of the same PR.

- Post-plan no longer starts the first review of a head. `bin/review-late-push-starter` starts it once `All checks settled` shows `REVIEW-WAIT:` and the `post-plan-running` label is off.
- No review is skipped. Every head still needs a done marker before it merges.
- Post-plan still starts one kind of review: a retry when the marker for the current head says `degraded=1`. The starter passes over `REVIEW-HOLD:`, so nothing else would retry it.
- The starter starts a head a second time when it still shows `REVIEW-WAIT:` 90 minutes after the first start. A review stops at 60 minutes, so that one is lost. It never starts a head a third time. This replaces "the next post-plan run fires again" in Consequences. After two lost reviews, run `bin/pr-review-now <PR>`.
- Post-plan no longer sends a DM when a run ends before the review has started, because every run now ends that way.
- A PR whose CI stays red gets no /pr-review until CI is green. A stacked PR gets none until it targets master.

## Addendum 2026-12-31: a proven patch-level dependency bump needs no marker

This addendum loosens a merge gate. A PR can now merge without a `pr-review-done` marker when a script proves that its whole diff is a patch-level version bump of the JS packages in `ibl5/`. The owner chose this. The owner rejected two other options: skipping every PR that changes only a lock file, and keeping the rule as it was.

`tools/postplan-harness/harness/boring_bump.py` owns the check. A PR passes only when all of these hold:

- The PR targets `master` from a branch in this repo, and the head SHA is the one being judged.
- The git trees of the merge base and the head differ in exactly two files, `ibl5/package.json` and `ibl5/bun.lock`. Both are plain files with mode `100644` on both sides.
- `package.json` changes only version strings under `dependencies`, `devDependencies` and `overrides`. No package is added, removed or renamed, and no other key changes.
- Each new version keeps the same range prefix, major and minor numbers, and has a higher patch number.
- `bun.lock` records the same version changes. Each changed package entry keeps its name, the default registry and its dependency map. Its version moves by a patch step and its `sha512` hash changes with it.

Two older statements on this page no longer hold. "No review is skipped" has this one exception. "Only Dependabot PRs merge without one" now reads: a Dependabot PR, or a PR that this check proves, merges without a marker.

These parts of the gate stay the same:

- The slim review seat, `REVIEW-HOLD:`, the master-red brake, `human-signoff`, the bun audit job and every other required check still apply.
- A newest marker with a finding or a degraded review blocks the exemption, whichever tree it names. So does a held slim review. So does a held marker that carries a PR diff fingerprint when the current fingerprint cannot be read, because that marker may cover this diff. The PR then needs a clean /pr-review.

The script runs from `master` in the status job and from the main checkout in the harness and the starters. It reads the PR's files as data and never runs code from the PR. Every read error and every unknown shape means a review is required. An exempt PR shows a success status whose description opens with `REVIEW-EXEMPT:`. Nothing writes a marker for it.

`bin/pr-review-now` starts no review for an exempt PR, and `bin/review-late-push-starter` leaves no stamp for it. When only the status job hit a read error, the 15-minute sweep settles the PR again. When arming hit one, the PR is held with a reason that names `bin/post-plan-now --auto`.

The accepted risk is that no AI reviewer reads the new package version. The audit job and the tests are the remaining checks.
