---
description: Disarm auto-merge on an armed PR when a push changes the PR's own diff, in CI and before each post-plan fix-loop push.
last_verified: 2026-12-03
---

# ADR-0312: Armed-push recheck

**Status:** Accepted
**Date:** 2026-12-02
**Deciders:** Owner

## Context

Auto-merge survived a later push in two places ([backlog#2069](https://github.com/a-jay85/IBL5-backlog/issues/2069)). Inside a post-plan run, Phase 6.5 arms the PR and the Phase 7 fix loop then pushes and watches CI again. The harness re-checked held runs only, so an armed PR could merge code no review saw (PRs 4268 and 4283 merged that way). Outside a run, nothing re-checked at all. A scan of the last 100 merged PRs found 96 armed, 71 with a head change while armed, and 32 with a non-merge commit or a force-push while armed. The other 39 head changes were clean update-branch merge commits, which must stay armed ([ADR-0081](0081-scheduled-branch-update-for-armed-behind-prs.md)).

## Decision

Disarm an armed PR when a push changes the PR's own diff.

`apr_decide` in `bin/lib/armed-push-recheck.sh` decides in this order:

1. A PR that is not armed keeps its state.
2. A dependabot author keeps its arm, because `.github/workflows/dependabot-auto-merge.yml` re-arms those PRs on every push.
3. An arm newer than the push keeps.
4. An unreadable fingerprint disarms.
5. An equal `hs_diff_fingerprint` (the -U0 patch-id of base...head) keeps.
6. Anything else disarms.

The workflow `.github/workflows/armed-push-recheck.yml` runs on `pull_request` (GitHub blocks `pull_request_target` in this repo, see [ADR-0223](0223-hotfix-merge-lane.md)), checks out master only so the script is master's, passes every PR value through `env:`, and disarms with CI_PAT so follow-on workflows fire. The PR's own copy of the workflow file runs, so a PR could edit it away. Both new files are in `_ARMING_PATHS`, but post-plan checks that hold only at arm time. A push made after arming that edits or deletes the workflow, or the script it sources, runs the PR's own workflow copy and can turn off the recheck meant to catch that push. The script comes from master (the checkout uses `ref: master`), so an edit to the script alone changes nothing until merge. Residual risk: a post-arm edit to the workflow file. Nothing disarms on that push yet.

Inside post-plan, `_ci_fix_loop` runs a `before_push` hook that disarms an armed PR before each fix push. The run then ends held on arming condition 21, which no second-review seat can clear.

`bin/test-armed-push-recheck` pins the rule, the workflow shape and a replay of the 100-PR corpus.

## Alternatives Considered

- Disarm on every push. Rejected because 39 of 71 post-arm head changes were clean update-branch merges that must stay armed.
- Re-check after the fix loop returns. Rejected because the loop watches CI after its push, and an armed PR can merge during that watch.
- `pull_request_target`. Rejected because GitHub blocks it by default in public repos from 2026-12-02, and `bin/check-workflow-run-interpolation` fails any workflow that names it. A `workflow_run` trigger was also rejected because it carries no before SHA.
- The merge-commit flag or the pusher's identity as the keep test. Rejected because every push comes from one account, and a merge-commit flag lets a merge with extra edits through.
- A new arming condition. Rejected because it renumbers the arming table, and condition 21 is add-only with no clearing seat.

## Consequences

- An armed PR can no longer merge a diff that no review saw, in or out of a post-plan run.
- Clean update-branch merges and clean rebases keep their arm.
- An armed PR whose Phase 7 fix loop pushes now ends held and needs a re-run of `bin/post-plan-now`.
- A disarmed PR waits for `bin/pr-cycle` or a hand run. If `gh pr merge --auto` on an already-armed PR does not refresh enabledAt, the check fails safe with a disarm and a comment.
- The workflow is a privileged context. It stays safe by never running PR code.
- A PR that edits the workflow file runs its own copy of the workflow. The script always comes from master. Both paths are in `_ARMING_PATHS`, so an edit made before arming waits for the owner.

## References

- [`bin/lib/armed-push-recheck.sh`](../../../bin/lib/armed-push-recheck.sh): the keep-or-disarm rule.
- [`bin/test-armed-push-recheck`](../../../bin/test-armed-push-recheck): harness and corpus replay.
- [`.github/workflows/armed-push-recheck.yml`](../../../.github/workflows/armed-push-recheck.yml): the trusted trigger.
- [`tools/postplan-harness/runner.py`](../../../tools/postplan-harness/runner.py): `_recheck_armed_after_fix` and the `before_push` hook.
- [ADR-0081](0081-scheduled-branch-update-for-armed-behind-prs.md): the update-branch merges that keep their arm.

## Update 2026-12-03: retired

The armed-push recheck was retired with mechanical approval. It kept an approved diff from changing, and it would disarm every PR the `/pr-burndown` fix session pushes to. See [ADR-0323](0323-ci-decides-merges.md).
