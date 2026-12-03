---
description: An owner's chat approval of a PR arms auto-merge only through bin/owner-approve, which posts the approval first. A plain approval arms at once; a fix-first --finish or a chain carry arms only when a post-plan READY verdict covers the PR head's tree.
last_verified: 2026-12-03
---

# ADR-0251: Arm owner-approved PRs through `bin/owner-approve`, bound to the head's tree

**Status:** Accepted
**Date:** 2026-11-13
**Deciders:** ajaynicolas

## Context

The owner-approval rule told a session to post a comment, and `pr-burndown` told a different session to add `human-approved` and run `gh pr merge --auto` by hand. Nothing checked that the post-plan verdict covered the head being armed. Nothing waited out a live post-plan run. The comment needed hand-escaped quoting. A push after the verdict, or a rebase, could be armed on a verdict for older content.

## Decision

An owner's chat approval goes through `bin/owner-approve N "<words>"`. The script posts the approval comment first. It then waits up to `--timeout` seconds (default 3600) for any live post-plan run on the PR. It adds `human-approved` and runs `gh pr merge --squash --auto --match-head-commit <head>` only when four checks pass:

1. The newest verdict comment was posted by the current `gh` login.
2. Its banner word is `READY` or `READY WITH NOTES`.
3. Its reviewed tree (the last `**Re-reviewed tree:**` line, else the last `**Reviewed tree:**` line) equals the tree of the PR head commit.
4. GitHub accepts the same head through `--match-head-commit`.

Every other outcome fails closed: a missing or `unrecorded` tree line, a `gh` read error, a foreign author, a `NOT READY` banner, or a tree mismatch such as a rebase produces. The script posts a reason comment and exits 4. If the merge call fails after the label was added, it removes the label again. It never uses `--admin`.

When the owner wants a fix first, `--fix-first="<condition>"` records the condition and the head in a hidden `<!-- owner-approve mode=… head=… -->` line of the approval comment and exits 6. After the fix is pushed, `--finish` requires a new head, the PR's worktree clean at that head, and a pass from `bin/lib/prefire-verify` there. It then waits, checks the verdict, and arms. The comment is the record, so no state file exists. `CLAUDE_HEADLESS` makes the script refuse and post nothing.

The human-signoff hold and its classifiers do not change. The script adds `human-approved` at the moment `pr-burndown` added it by hand, after the owner's words. It adds three refusals that did not exist before: the verdict check, the tree binding, and the live-run wait. Enforcement and tests: `bin/owner-approve`, `bin/test-owner-approve`, and CI leg 1 in `.github/workflows/harness-legs.txt`.

## Alternatives Considered

- Binding on the head sha. The sticky records only a tree, so this needs a post-plan harness edit, and it refuses an empty rebase that left the content identical. Rejected because: the harness is out of scope and a squash merge depends on content.
- Reading `reviewed_head_sha` from the harness state file. Rejected because: the file lives on one machine and is missing on another.
- Holding fix-first state in a file under `~/.cache`. Rejected because: it is a second source of truth the PR never shows. The approval comment already survives a session change.
- Blocking in the background until the fix is pushed. Rejected because: a fix has no time bound, so the process would outlive its caller. The wait for a post-plan run is bounded, so the script owns that wait.

## Consequences

- Positive: a push or rebase after the verdict can no longer be armed on the old verdict.
- Positive: every session arms through one tested path, and the comment's quoting is no longer hand-escaped.
- Negative: a sticky layout without a tree line refuses. That is the safe failure and needs a human to re-run post-plan.
- Negative: the rule now widens who runs the arm, from `pr-burndown` sessions to any session that sees an owner approval.

## References

- `bin/owner-approve`
- `bin/test-owner-approve`
- `.claude/rules/auto-commit.md`
- `.claude/skills/pr-burndown/SKILL.md`
- `bin/lib/held-prs.sh`
- `bin/lib/prefire-verify`

## Update 2026-11-30: fix-first carry and a prefire DB retry

[backlog#2136](https://github.com/a-jay85/IBL5-backlog/issues/2136). A fix-first `--finish` asks post-plan to re-review the fixed head. That re-review can push its own fix commits, which moves the head. Before this update, `bin/owner-approve` refused every moved head and asked the owner to run `--finish` again.

Now `bin/owner-approve` carries the fixed head to the new head when four checks pass:

- `harness.approval_carry fix-first-chain` finds a path of post-plan `fix` ledger links from the fingerprint that this run's `fix-first-scope` link recorded to the new head's fingerprint. It walks only links recorded at or after that scope link.
- The chain moved no gate file and no UI path.
- `bin/lib/prefire-verify` passes on the new head.
- The final verdict on the new head is READY.

A commit by a human, or any commit with no `fix` link, leaves the chain. The script then refuses with the same message as before.

The script does not reuse `approval_carry check`. That query starts from a `fix-first-finish` link, and `_oa_arm` writes that link only after `gh pr merge --auto` succeeds. Writing it earlier would let `--carry` treat an unchecked fix as finished.

[backlog#2142](https://github.com/a-jay85/IBL5-backlog/issues/2142). When `bin/lib/prefire-verify` exits 3 and prints the line for an unreachable worktree DB, `_oa_prefire` starts the worktree stack with `bin/wt-stack start <slug> --seed --force` and runs prefire once more. This is the same sequence `bin/pr-refire-after-job` uses. The script stops the stack afterwards. When the stack fails to start, the script skips the retry and names the start exit code in its refusal. An exit 3 for any other reason, or for the main DB, refuses at once as before.

## Update 2026-12-02: fix-first --finish re-runs post-plan on a stale tree

A fix-first `--finish` on [PR #4397](https://github.com/a-jay85/IBL5/pull/4397) refused on 2026-12-01. The fix commit changed the tree, and nothing had fired post-plan on the new head, so the newest READY verdict covered the old tree. Before this update, `_oa_verdict` gave the single stale-tree re-review only to a plain approval with a read diff fingerprint. Every fix-first finish whose caller did not fire post-plan first refused and could never arm.

Now `_oa_verdict refire` returns 11 for a fix-first `--finish` too. `bin/owner-approve` then runs the same `_oa_refire` path that a plain approval runs. It never re-fires under `CLAUDE_HEADLESS`, it waits in place of a fire when a run is live, and it needs a clean worktree at the PR head. The fix-first checks before it stay: the head moved past the recorded head, and `bin/lib/prefire-verify` passed on it. After the re-review, `_oa_fixfirst_carry` handles a head that post-plan's own fix commits moved.

The script still arms only on a READY or READY WITH NOTES verdict whose tree equals the head's tree. The final verdict pass never re-fires, so a second stale verdict or a NOT READY verdict refuses. One call re-fires at most once.

A fix-first record skips the diff-fingerprint test that a plain approval needs. A fix-first fix changes the PR's own lines by design, so the fingerprint cannot match. Prefire and the binding of the verdict to the head's tree do that job instead.

## Update 2026-12-02: a plain approval arms at once

The owner decided that a plain approval arms auto-merge in the same call. `bin/owner-approve` no longer waits for a post-plan run or reads a verdict on a plain approval. The required checks still gate the merge.

The script keeps carry-over. `--carry`, and a plain approval carrying across a rebase or a master merge, work as before. A fix-first `--finish` keeps the wait, the READY verdict and the kept-items re-review. A chain carry still needs READY.

The post-plan harness now guards against a changed diff. It compares the PR's own-diff fingerprint before each push, after the Phase 2 merge, after a rebase-only run and at the end of the run. A covered change keeps the arm. A carry-eligible change turns auto-merge off and leaves `--carry` to decide. Anything else turns auto-merge off and DMs the owner the changed lines once.

The owner rejected the freeze design in PR #4526. The after-merge step `bin/post-merge-steps/close-pr-4526` closes that PR.
