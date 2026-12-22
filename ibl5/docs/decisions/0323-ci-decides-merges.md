---
description: CI alone decides merges. Post-plan arms every PR it opens, review and one fix round stay advisory, and the owner's approval scripts, approval carry, plan-hold label and armed-push recheck are deleted. The depends-on and golden-change guards move into the Meta checks job.
last_verified: 2026-12-22
---

# ADR-0323: CI decides merges

**Status:** Accepted
**Date:** 2026-12-03
**Deciders:** Owner

## Context

Post-plan reviewed each PR it opened and then held the arm on a long list of conditions. A hold needed an owner step to clear: `bin/owner-approve` ([ADR-0251](0251-owner-approve-script.md)), an approval carried across a fix push, a ledger of amendments, an orange plan-hold label, and a job that re-fired post-plan after the approval ran. The armed-push recheck ([ADR-0312](0312-armed-push-recheck.md)) disarmed any push that changed an approved diff. The cost was a growing pile of held PRs and a fix loop that fought its own recheck. On 2026-12-03 the owner decided that CI alone decides merges, unless CI misses a guard whose absence would break prod.

## Decision

Post-plan arms every PR it opens. Review and one fix round stay, and `evaluate()` still returns a verdict, but all of it is advisory. Findings post as one PR comment that keeps the `reviewed-head` marker. Findings the fix round did not fix go into one backlog issue per PR, edited in place on a later run. Post-plan creates no review threads. Threads from humans and bots still block a merge.

Two guards that held a PR in post-plan now run as steps in the Meta checks job of `.github/workflows/pr-meta-checks.yml`: `Depends-on guard` and `Golden-change guard`. They reuse `pr_dep_holds` and `pr_golden_hold` from `bin/lib/pr-armable.sh`. A golden-file change needs a `Golden-change: <reason>` line in the PR body. A failed Meta check cannot re-run itself when a dependency merges, so the 15-minute sweep in `bin/settle-pr-status` re-runs a failed Meta check once every dependency has merged.

`human-signoff` is unchanged. A UI diff still waits for the `human-approved` label, and the owner adds it with `gh pr edit <N> --add-label human-approved`. A non-UI PR the owner approves in chat gets `gh pr merge <N> --squash --auto`.

`/pr-burndown` becomes a plain Claude session per PR. It rebases, fixes findings and CI failures, pushes, resolves the threads it fixed and arms the PR. It never fires post-plan. It never blanket-arms a PR it did not fix, because some open PRs are held on purpose.

Deleted: `bin/owner-approve` and its test, `bin/pr-refire-after-job` and its test, the approval carry, ledger and amendments harness modules, the plan-hold label module, and the armed-push recheck (workflow, script, test, live step and corpus). `bin/postplan-fix` stays, because `bin/post-plan-fleet` runs it.

## What the owner gives up

After merge, none of these holds a non-UI PR any more:

- The owner review of parity day PRs ([ADR-0300](0300-jsb-parity-local-mode.md)). A day PR with no golden change merges on green checks. One that changes golden files stays red until its body has a `Golden-change:` line.
- A plan's `auto_merge: false`, including destructive migrations and security surfaces.
- Arming condition 18, the irreversible-change check.
- Condition 20, removed guards.
- Condition 17, the gate backtest.
- Condition 10, the pipeline-authored floor.
- Condition 15, red checks that are not required.
- The review verdicts (NOT READY and the like) as merge holds.

No required check replaces conditions 10, 17, 18 or 20. They judge changes to merge tooling, workflows and one-way operations, and this ADR reads them as review signals. The armed-push recheck is gone too, so a push after arming can merge a diff no review saw. The `/pr-burndown` fix session pushes to armed PRs by design.

## Alternatives Considered

- **Post threads, then resolve them.** Rejected because: post-plan posts from the owner's account, so a resolve-all could close the owner's own threads. A plain comment plus one backlog issue avoids it.
- **A push-to-master re-run step.** A Meta checks step on push to master would re-run a PR after its dependency merges. Rejected because: that job lacks `actions: write`. The sweep costs up to 15 minutes of delay.
- **Golden evidence read in CI.** CI would read trace evidence or branch prefixes for golden changes. Rejected because: CI lacks the plan and the replay data, so its copy would be weaker than a body line post-plan writes from the lift evidence.
- **Delete `armable.py` and the shared predicates.** Rejected because: shell and harness callers (`bin/pr-triage` among them) still use the shared predicates, and the advisory notes help a reader.
- **Keep the armed-push recheck.** Rejected because: it exists only to keep an approved diff from changing. With CI alone deciding merges, it would disarm every PR the fix session pushes to.

## Consequences

- Positive: no PR waits on an owner step except a UI diff or an unarmed PR the owner chose to hold.
- Positive: the approval scripts, carry logic, ledger, label and re-fire job leave the tree, so the harness has fewer paths that can fail closed.
- Negative: the holds listed under "What the owner gives up" are gone, and no required check replaces four of them.
- Negative: a failed `Depends-on guard` can wait up to 15 minutes for the sweep to re-run it.
- Negative: hold-repeat, rebase-only, red-CI rescue and held-unchanged paths in the harness, `bin/pr-cycle` and `bin/post-plan-fleet` can no longer trigger. A backlog issue tracks their removal.

## Lineage

It retires the owner-approval hold path of [ADR-0251](0251-owner-approve-script.md), the second-reviewer hold clearing of [ADR-0231](0231-second-reviewer-clears-holds.md), the owner-held parity day PR of [ADR-0300](0300-jsb-parity-local-mode.md), and the armed-push recheck of [ADR-0312](0312-armed-push-recheck.md). Each carries an Update section.

## References

- `.github/workflows/pr-meta-checks.yml`
- `bin/settle-pr-status`
- `bin/lib/pr-armable.sh`
- `.claude/skills/pr-burndown/SKILL.md`

## Addendum 2026-12-06: arming waits for a passing plan-fidelity verdict

Post-plan no longer arms every PR it opens. It arms only when the selected plan-fidelity verdict is READY or READY WITH NOTES. A NOT READY or missing verdict leaves the PR unarmed and held for the owner, and disarms a PR an earlier run armed. Rebase-only runs no full review. It reads the verdict on the PR's last harness-posted sticky, and it holds when a small review of the files both the PR and the new master commits changed finds an important problem. The red-CI rescue also runs the interdiff code review over the files its CI fix changed and holds on any important finding. A run that declines to arm rewrites a sticky that still reads as passing. `bin/pr-triage` keeps its `VERDICT-HELD` bucket from ADR-0069, without the per-reason tokens, so the triage sweep arms only a passing, armed sticky. Once a PR is armed, required CI checks and the `human-approved` label on a UI diff still decide the merge, as this ADR states.

## Addendum 2026-12-07: the slim review seat joins the verdict gate

ADR-0328 adds a second check to the 2026-12-06 arming rule above. Post-plan arms only when the slim review seat does not hold the PR and the plan-fidelity verdict passes. The seat holds on an important finding or when it ran degraded, and it writes a `slim-review` hold line on the sticky. Rebase-only and the red-CI rescue read both that line and the verdict on the last sticky, and their small reviews now run on the slim seat. A sticky with no verdict still holds, as under the 2026-12-06 rule. Every hold also turns off auto-merge on a PR that was armed. Once a PR is armed, required CI checks and the `human-approved` label on a UI diff still decide the merge.

## Addendum 2026-12-07: the plan-fidelity verdict no longer gates arming

The 2026-12-06 addendum above made post-plan arm only on a READY or READY WITH NOTES plan-fidelity verdict. That review is now removed (ADR-0328 addendum of the same date). Post-plan arms when the slim review seat ran on the head and does not hold the PR. A sticky with no fidelity verdict no longer holds. Once a PR is armed, required CI checks and the `human-approved` label on a UI diff still decide the merge.

## Addendum 2026-12-08: arm waits for /pr-review

[ADR-0332](0332-arm-waits-for-pr-review.md) adds one more wait before the arm. Post-plan leaves the PR unarmed until /pr-review writes a trusted `pr-review-done` marker for the PR's current tree, and the /pr-review runner arms it after that. A marker with an unanchored important finding or a degraded review holds the PR. Once a PR is armed, required CI checks and the `human-approved` label on a UI diff still decide the merge.

## Addendum 2026-12-15: CI carries the post-plan hold

CI's `All checks settled` status now carries the post-plan review's hold. The sticky stops being advisory for its slim hold line, and CI still decides every merge. The other sticky hold conditions stay advisory. See [ADR-0332](0332-arm-waits-for-pr-review.md) addendum 2026-12-15.

## Addendum 2026-12-21: arming ignores the plan merge flag

Arming no longer reads a plan's `auto_merge:` or `hold_trigger:` key, and arming condition number 7 is retired. Plans and `bin/check-plan` keep both keys until the later slices of ADR-0364 merge. See [ADR-0364](0364-remove-plan-auto-merge-decision.md).
