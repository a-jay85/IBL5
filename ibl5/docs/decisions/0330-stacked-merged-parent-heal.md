---
description: ADR-0330. When a stacked branch has no recorded parent tip and its parent PR merged into master, branch_base_heal_merged_parent switches iblBase to master, but only when GitHub and local history prove the branch holds no parent work.
last_verified: 2026-12-07
---

# ADR-0330: Heal a stacked branch whose parent PR merged

**Status:** Accepted
**Date:** 2026-12-07
**Deciders:** postplan-heal-merged-parent-base plan

## Context

[ADR-0296](0296-stacked-parent-tip-record.md) stops every replay of a stacked branch with no proven parent tip. One hand restack set only `iblBase`. The parent PR #4577 then merged, and GitHub retargeted the child PR #4606 to master. The post-plan harness stopped #4606 at base-resolve until the owner set `iblBase=master` by hand.

## Decision

`branch_base_heal_merged_parent` in `bin/lib/branch-base.sh` switches such a branch to master when every check holds. Its PR targets master, the target is the fetched origin/master tip, and exactly one non-fork PR from the parent head merged into master with none open. No branch commit is reachable from any head the parent PR ever had, none is in the PR's final commit list, and none shares author email and author time with a parent commit. Every gh failure, timeout, or offline run (`BRANCH_BASE_OFFLINE=1`) keeps the ADR-0296 stop. The harness `_replay_upstream` and `bin/postplan-fix --headless` call the helper only when `branch_base_replay_upstream` returns 3, and then replay from the merge-base. `branch_base_replay_upstream` stays offline and read-only, and it gains no merge-base fallback.

The helper checks every historical head because `gh pr view --json commits` lists only the final head's commits. In the last 60 merged PRs, 21 were force-pushed, #4577 ten times. A child forked from an older head holds commits absent from that list. The helper therefore excludes the final head plus every force-push before and after head. It uses the GraphQL `filteredCount` and `hasNextPage` fields to prove it saw every force-push. The author email and time check catches parent commits the child rebased, cherry-picked or amended.

## Alternatives Considered

- **A merge-base fallback in the replay rule.** Rejected because [backlog#2025](https://github.com/a-jay85/IBL5-backlog/issues/2025) removed that fallback, and it replays parent commits as branch work.
- **Heal when origin/<parent> is gone.** Rejected because a deleted branch says nothing about which commits the child holds.
- **Patch-ids.** Rejected because they change under conflict resolution and squash.
- **The final commit list alone.** Rejected because it misses commits from a force-pushed parent head.

## Consequences

- Positive: a child of a merged parent ships without a hand config edit.
- Positive: every unproven case keeps the ADR-0296 stop and its message.
- Negative: some gaps remain. Parent commits that were never pushed, or were force-pushed away before the PR opened and later changed, escape the head checks. A child that squashed parent work and its own work into one commit escapes them too.
- Negative: a child commit whose author email and second equal a parent commit's makes the heal refuse when it could have healed. The stop then stands.
- Negative: one paged GraphQL call and possibly one SHA fetch per heal attempt.

ADR-0296 is append-only and is not edited.

## References

- `bin/lib/branch-base.sh` (`branch_base_heal_merged_parent`)
- `tools/postplan-harness/harness/adapters/gitad.py` (`_replay_upstream`)
- `bin/postplan-fix`
- `tools/postplan-harness/tests/test_gitad_branch_base.py`
- `bin/test-postplan-fix`
