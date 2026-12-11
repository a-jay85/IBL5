---
description: A GitHub Actions workflow that finds open PRs stuck BEHIND master and refreshes them via the update-branch API using CI_PAT. Triggered on push to master (auto-merge-armed PRs only, coalesced) and on a best-effort schedule (all open non-draft PRs, debounced on an hour of master quiet), guarded by concurrency-cancel, so PRs stay current without manual intervention and without a CI storm per merge. Amended 2026-09-29: only the head of the merge line is kept current. Amended 2026-10-04: post-plan's BEHIND cap now leaves armed PRs to this workflow. Amended 2026-10-10: bin/pr-triage --arm updates only the head of the line. Amended 2026-10-11: the merge line skips PRs labeled post-plan-running, and post-plan absorbs a stack of clean update-branch merges. Amended 2026-10-26: armed PRs labeled hotfix sort first, and a label-triggered dispatcher starts the pass at once. Amended 2026-11-03: a settled verdict on the PR the line holds on dispatches one head-of-line pass. Amended 2026-11-08: push passes no longer sleep 300 seconds before the bot-commit wait. Amended 2026-12-11: a head that starts to wait on /pr-review dispatches one head-of-line pass.
last_verified: 2026-12-11
---

# ADR-0081: Scheduled branch-update for armed PRs stuck BEHIND master

**Status:** Accepted
**Date:** 2026-07-07

## Context

An armed auto-merge PR merges only when its branch is up to date with master. When a PR falls BEHIND (master advanced after the PR was armed), auto-merge stalls until something refreshes the branch. The eager-rebase workflow handled this on push to master, but its `paths-ignore` deliberately skips markdown/docs and `.claude/**` pushes — so a doc-only PR merging to master never triggers a rebase, leaving any armed PR it put BEHIND stuck indefinitely. Until now the only fix was a human manually calling the update-branch API on each stuck PR.

## Decision

Add a new scheduled workflow, `.github/workflows/update-behind-prs.yml`, running every 15 minutes (`*/15 * * * *`, plus `workflow_dispatch`). It enumerates open, auto-merge-armed PRs targeting master via GraphQL, and for each PR whose `mergeStateStatus` is `BEHIND` (and not conflicting) calls the `update-branch` REST API (`gh api -X PUT repos/{owner}/{repo}/pulls/{number}/update-branch`) — a **merge** commit from master, not a rebase. The `gh` CLI authenticates as **`CI_PAT`** (not the built-in `GITHUB_TOKEN`) so the resulting push triggers CI on the refreshed branch. Loop safety is two-layered: a `concurrency` group with `cancel-in-progress: true` prevents overlapping ticks, and a per-PR gate skips any PR with a `queued`/`in_progress` check run on its head commit, so a branch is never re-updated while its prior CI is still running. Conflicting PRs (`DIRTY`/`CONFLICTING`) are skipped and logged for manual resolution.

**Amended 2026-08-24 (scope + debounce).** PR #1936 widened the selection from auto-merge-armed PRs to *every* open non-draft PR targeting master, so long-lived branches stay fresh continuously. That made the per-tick cost scale with the whole PR set: because a master merge is exactly what puts every open PR BEHIND, the first tick after any merge updated all of them at once — measured on 2026-08-24 at 30 PRs × ~11 workflows ≈ 330 CI runs, twice in one afternoon (16:16 and 17:45 UTC ticks, following the #1971 and #1947/#1975 merges).

The workflow is therefore **debounced on master quiet time**: a scheduled tick exits early unless master's last commit is at least `DEBOUNCE_SECONDS` (3600) old. A burst of merges now coalesces into one update pass after the burst ends, rather than one storm per merge. `workflow_dispatch` bypasses the debounce so on-demand unsticking and the dispatch smoke test are unaffected. If master's commit date cannot be read, the debounce **fails open** (proceeds) — a transient API error must not silently park PR updates indefinitely.

**Amended 2026-08-28 (push trigger + event-dependent scope).** The `schedule` trigger turned out to be unreliable enough that it cannot carry a latency-sensitive job. On 2026-08-27/28 GitHub delivered ~3 of ~96 expected ticks, leaving three green armed dependabot PRs (#2008, #2010, #2011) stuck BEHIND with nothing to unstick them; PR #2017 moved the cron off the quarter-hour on the theory that this repo's own Actions volume was triggering the documented high-load drop, and that did not help. Measurement ruled the load theory out: the delay hit **every** scheduled workflow in the repo simultaneously (`pr-collisions-cron` ~11-12h late, `doc-freshness-audit` ~9.5h, `cache-dependencies` ~5.5-9.7h) on the two days with the *lowest* run volume of the week (950 and 1054 runs, versus 2907 on 08-24 when crons fired on time). The delay is GitHub-side and not reachable by any change to this repo.

The workflow therefore stops depending on `schedule` for the part that matters. It now also triggers on **`push` to master** — the exact moment every open PR goes BEHIND — reusing the retired eager-rebase workflow's `paths-ignore` list so doc-only merges do not fire a pass. `push` and `workflow_dispatch` are not subject to the schedule-event delay.

That re-opens the storm this ADR's 2026-08-24 amendment closed, since a push cannot be debounced on master quiet time (a push means master moved ~0s ago, so the quiet check would skip every push run and make the trigger a silent no-op). Two mechanisms replace it, and this is exactly the "narrow the scope back toward armed PRs" lever the Consequences section named:

- **Scope is now event-dependent.** A `push` pass covers **auto-merge-armed PRs only** — the PRs where BEHIND is actually blocking a merge. Measured against the live PR set on 2026-08-28 that is 3 PRs (≈33 CI runs per merge) versus 33 (≈363). `schedule` and `workflow_dispatch` keep the full #1936 all-open-PRs scope, so long-lived branches still get their freshness sweep; that expensive pass simply stays on the infrequent triggers, where its cost is bounded by the existing hour-quiet debounce.
- **Push passes coalesce on a `PUSH_COALESCE_SECONDS` (300) wait.** A second merge during the wait starts a new run, and `cancel-in-progress` kills the first, so a burst of back-to-back merges still produces one update pass.
- **Retry budgets are now event-dependent too, because every timing constant here was calibrated for a cold scheduled tick.** A scheduled tick runs after master has been quiet for an hour: GitHub has long since settled `mergeStateStatus`, the runner pool is idle, and — decisively — a PR skipped on this tick is retried by the next tick 15 minutes later, so a skip is a *deferral*. A push pass has none of those properties. It fires while GitHub is still recomputing mergeability across the whole open-PR set, while the runner pool is saturated by the merge that just landed, and with **no next tick** — the run after a push is the next master merge. There a skip is not a deferral but a silent permanent miss, on exactly the PRs the trigger exists to unstick, inside a run that still reports success. Worse, the armed PRs' head commits are the ones *most* likely to have CI in flight, so the pre-existing "skip if any check run is queued/in_progress" guard would have fired on essentially every push. On `push` therefore: `UNKNOWN_ATTEMPTS=20` (x3s) gives GitHub up to a minute to settle merge state, and `CI_WAIT_ATTEMPTS=10` (x60s) makes the CI-in-flight guard **poll** rather than skip once — deliberately the same shape as the `UNKNOWN` retry loop directly above it in the file. On `schedule` they stay at 5 and 0, since waiting there buys nothing the next tick would not. A push PR still not clear after the full wait emits a `::warning::` instead of a quiet summary line, because that case is a genuine miss a human may need to see, and the job carries `timeout-minutes: 60` so a patient pass can never hang a runner indefinitely.

A second daily cron (`30 11 * * *`) was added as an overnight full-sweep backstop: 11:30 UTC is 04:30 PDT and 03:30 PST — the same instant in both, because GitHub cron is UTC-only and never observes DST, so one entry covers the year. It is an additional draw on the same unreliable schedule lottery, not a guarantee, and is documented in the workflow as a backstop rather than a fix.

**Follow-up 2026-08-29 (auto-merge attribution).** The push trigger is only as good as the push events master actually emits, and on the day it shipped it did not cover the highest-frequency case in this repo. `dependabot-auto-merge.yml` armed auto-merge with the built-in `GITHUB_TOKEN`; GitHub attributes an auto-merge to whoever armed it, so those merges landed on master under `GITHUB_TOKEN` and its anti-recursion guard fired no workflows at all. Measured the same morning this amendment shipped: #2019, merged by a real user, fired the push pass and unstuck all three armed PRs — then #2010 auto-merged at 07:08:46Z as `app/github-actions`, put #2008 and #2011 straight back BEHIND, and produced zero runs. `paths-ignore` was ruled out: #2010 changed `package.json` and `package-lock.json`. Fixed by arming with `CI_PAT` (ADR-0017, amended 2026-08-29). The hazard's shape outlives the fix — any future automation that writes to master under `GITHUB_TOKEN` silently re-opens this hole, inside runs that all report success.

## Alternatives Considered

- **Extend the eager-rebase workflow with a `schedule`/`workflow_dispatch` trigger instead of a new file** — rejected: it uses a different update strategy (rebase + force-push, which rewrites commits) and a different scope (all open PRs, not just armed ones). For armed auto-merge PRs, `update-branch`'s merge commit is safer — it preserves the original commits and the auto-merge arming survives the update. Keeping the two workflows separate keeps each strategy focused and its concurrency group independent.
- **GitHub merge queue** — rejected: unavailable on personal accounts.
- **Use the default `GITHUB_TOKEN` for the update** — rejected: branch mutations made with `GITHUB_TOKEN` are silently ignored by GitHub's anti-recursion guard and do NOT trigger downstream CI, so the refreshed PR would sit with no CI and never merge. `CI_PAT` (already used by the eager-rebase workflow for this exact reason) avoids this.

## Consequences

- Positive: PRs left BEHIND auto-unstick with no human intervention — armed PRs on the master merge that put them BEHIND (push trigger, provided that merge emitted a push event — see the 2026-08-29 follow-up), and the rest within an hour of master going quiet (scheduled sweep). No end-to-end latency figure is claimed for the push path yet: a push run coalesces for 300s and then waits on any in-flight CI for up to 10 minutes per PR, so the real number depends on runner-pool contention and has to be measured from actual runs rather than inferred from the constants. Doc-only master merges are excluded from the push trigger by `paths-ignore`, but are still covered by the scheduled sweep, which was this ADR's original motivation.
- Positive: The merge-commit update strategy preserves original commits and keeps auto-merge armed across the refresh.
- Positive: Loop safety guarantees the same branch is never re-updated while its CI is live, so the job cannot thrash a PR.
- Neutral: The human-signoff hold is unaffected — refreshing a `feat:` PR's branch does not merge it while the `human-approved` label is absent; the required human-signoff check still gates the merge.
- Negative: A small recurring CI cost (one short job every 15 min); bounded and cheap, as most ticks find nothing to do and exit quickly.
- Negative (bounded by the debounce and, since 2026-08-28, by the event-dependent scope): an update pass still costs one full CI matrix per PR in scope. The debounce caps the scheduled all-open pass at roughly one per quiet period instead of one per merge; the armed-only push scope caps the per-merge pass at the PRs that BEHIND actually blocks. Neither makes an individual pass cheaper.
- Negative: while master moves more often than once an hour, PRs go un-updated. Acceptable: this workflow never merges and never arms auto-merge, so a stale-but-clean PR blocks nothing — and `workflow_dispatch` forces a pass when one is actually needed.

## Addendum — CI-wait guard removal (2026-09-10)

The per-PR check-run gate described in the Decision section above, and the event-dependent
retry budgets added by the 2026-08-28 amendment, are **removed**. The original figures were
`CI_WAIT_ATTEMPTS=10` on `push` (10 x 60s, poll-then-warn) and `CI_WAIT_ATTEMPTS=0` on
`schedule`/`workflow_dispatch` (skip immediately, defer to the next tick). Both are gone; a
BEHIND PR is now refreshed unconditionally on every trigger.

The guard rested on a premise that does not survive inspection: that a queued/in_progress check
run on a BEHIND PR's head commit is worth preserving. `master` enforces strict required status
checks, so a PR that is BEHIND cannot merge on checks computed against its stale head — those
runs are already doomed at the instant the guard observes them. Waiting up to ten minutes per
PR for a doomed run to finish bought nothing but wall-clock, and on a `push` pass it fired on
essentially every armed PR, because a push is precisely when those PRs have CI in flight.

Nothing replaces the guard, because the replacement was already in place. The `update-branch`
push **is** the cancel signal. Every workflow in `required_status_checks.contexts` carries
`cancel-in-progress: true` on a ref-keyed (or PR-number-keyed) concurrency group, confirmed
2026-09-10:

- `.github/workflows/tests.yml` — Tests and Analysis
- `.github/workflows/e2e-tests.yml` — E2E Tests
- `.github/workflows/pr-meta-checks.yml` — Meta checks
- `.github/workflows/human-signoff.yml` — human-signoff

So the new head commit cancels the stale run and starts the only run that can actually satisfy
the merge gate. Cancel and update remain the same action: the workflow no longer reads check-run
state at all, so no code path can invalidate CI without calling `update-branch` in the same loop
iteration.

**This addendum supersedes two Consequences bullets above.** The bullet reading "a push run
coalesces for 300s and then waits on any in-flight CI for up to 10 minutes per PR" no longer
describes the workflow — a push run coalesces for 300s and then updates. The bullet reading
"Positive: Loop safety guarantees the same branch is never re-updated while its CI is live" is
withdrawn: that guarantee is deliberately abandoned, and the thrash it prevented is bounded
instead by the workflow-level `concurrency: update-behind-prs` group with `cancel-in-progress:
true` (one pass at a time) plus the `DEBOUNCE_SECONDS` (3600) quiet-time gate and the
`PUSH_COALESCE_SECONDS` (300) coalesce window, all unchanged.

`timeout-minutes` drops from 60 to 30, since the 10-minute-per-PR CI wait it was sized around no
longer exists; the remaining consumers are the 300s coalesce and the `UNKNOWN_ATTEMPTS`
mergeability retries.

Accepted cost: a human who pushes to a PR moments before a sweep can have that push's CI
cancelled by the refresh. This is self-correcting — the refresh immediately re-triggers CI on
the merged head, so the developer loses a partial run, not a result, and the run they get back
is the one that can actually merge. A head-commit-age guard was considered and rejected: see the
plan's trade-offs, but in short `committedDate` is authorship time rather than push time, so it
misfires in both directions, and any window wide enough to protect a CI run is the wait loop
this change exists to delete.

## Addendum — eager-rebase workflow restored as manual-dispatch-only (2026-09-10)

`## Alternatives Considered` above rejects folding rebase-and-force-push into this workflow,
and `## References` below records the eager-rebase workflow as "retired". Both sentences stay
as written: they were true of the **auto-firing** workflow, and that workflow is still retired.

What changed is narrower. `.github/workflows/rebase-prs.yml` has been restored as a
**`workflow_dispatch`-only** workflow (no `push` trigger, no `schedule`), so the rebase
strategy is available on demand when an operator deliberately starts it and watches it settle.
The trigger that caused the retirement — a rebase storm across the whole open-PR set on every
master merge (#1949) — is **not** restored, and the restored file's header comment says so.

This does not disturb the decision this ADR records. The separate-files conclusion at
`## Alternatives Considered` is *reinforced*, not reversed: the two workflows remain distinct
files with independent `concurrency` groups (`update-behind-prs` and `rebase-prs`), because
concurrency groups are repo-scoped and the canceling run's setting wins — a shared group would
let a scheduled `update-behind-prs` tick cancel a manual rebase mid-flight. Their strategies
still differ exactly as described above: merge commit (preserves commits, keeps auto-merge
armed) versus rebase + force-push (rewrites commits, linear history, drops orphaned stacking
remnants). When both touch the same branch, `--force-with-lease` in the rebase workflow fails
safe rather than clobbering.

Two corrections were made to the restored script relative to its retired form:

- The force-push exit status is now checked. In the retired version the `git push` was a
  bare command inside a `then` block; under `bash -e` (GitHub Actions' default for `run:`
  blocks) a rejected `--force-with-lease` aborted the entire step — the batch stopped at
  the first rejection, remaining PRs went unrebased, and no step summary was written. The
  restored script puts the push in a condition so a rejection is reported per-PR and the
  loop continues.
- A `dry_run` input was added. It rebases each branch locally to prove it applies cleanly,
  prints every commit the Phase 1.5 orphan heuristic would drop, and pushes nothing — the
  only cheap guard against that heuristic's false positive (two open PRs carrying a genuinely
  identical diff look like an orphan pair).

## References

- `.github/workflows/update-behind-prs.yml` — the workflow this ADR introduces.
- the eager-rebase workflow (retired; its `paths-ignore` gap was the motivation for this ADR; its `CI_PAT` pattern was adopted here).
- `.github/workflows/rebase-prs.yml` — the same workflow restored on 2026-09-10 as manual `workflow_dispatch` only, with no auto-trigger. See the 2026-09-10 addendum above.

## Addendum: head-of-line merge line (2026-09-29)

### Context

Measured 2026-09-28. There were 31 open non-draft PRs. After GitHub settled mergeability, 27 were BEHIND, 2 BLOCKED, and 2 DIRTY. Master took 10 to 28 merges on a typical day over the prior 10 days. The repo ran about 2500 Actions runs in about 1.5 days. Each master move sent freshness work to many PRs at once. Those runs competed for the account's concurrent-runner cap with the one PR that was next to land. The churn came from BEHIND updates. Conflicts were rare.

### Decision

The workflow now keeps only the head of the merge line current. The merge line is every PR that has native auto-merge armed, is not a draft, and is based on master. It is ordered by arm time (`autoMergeRequest.enabledAt`), oldest first, with PR number as the tie-break.

- Each pass picks the first line member that is not skipped. If it is BEHIND, the workflow calls update-branch on it and stops. Native auto-merge lands it once CI is green, and that merge push starts the next pass.
- A member is skipped when it has a merge conflict with master, or when one of master's required checks (`Tests and Analysis`, `E2E Tests`, `human-signoff`, `Meta checks`, `Infection PHP (per-PR diff)`, `All checks settled`) is failing on its current head. The list in `bin/merge-line-select` must match master's branch protection. On 2026-11-13 it still had only the first four, so a red run of the last two would hold the line. A past run on PR #3927 was reported to show this; that run was not checked. Pending, in-progress, and cancelled runs do not count as failing. A failing optional check does not count.
- A skipped PR stays armed. It gets a sticky comment marked `<!-- merge-line-skip -->` that names the reason. The comment is removed once the PR is eligible again.
- A head that is not BEHIND, or whose mergeability GitHub has not settled, holds the line. The pass does nothing further and never updates a younger PR ahead of it.
- Selection lives in `bin/merge-line-select`. `bin/test-merge-line-select` tests it against synthetic snapshots and one captured live snapshot.
- The all-open-PR schedule sweep and the daily 11:30 UTC sweep are removed. The off-quarter-hour cron stays as a head-of-line backstop, because GitHub drops scheduled runs.
- `workflow_dispatch` takes `pr` and `dry_run`. `pr` updates one named PR even when it is unarmed or red. A conflicted PR is still refused. `dry_run` reports the head, the skips, and the queue length and writes nothing. A dry run uses its own concurrency group, so it cannot cancel a live pass.
- `pr-canary.yml` covers the armed line only, read from `bin/merge-line-select --list`. Both workflows share one definition of the line.

### Unchanged

Branch protection, `strict: true`, the required checks, and every arming condition stay as they were. The line changes how an approved PR lands. It does not change what gets approved. `bin/pr-triage` still updates a newly armed BEHIND PR once at arm time. That update fires once per arm, so it adds no per-merge fan-out.

### Consequences

- A held or unarmed PR drifts BEHIND until it is armed. That is intended, since it cannot merge before it is armed.
- A PR whose required check fails only because its base is stale stays skipped until someone updates it. A `workflow_dispatch` run with `pr=<n>` does that in one step.
- A head whose required checks never finish holds the line. Nothing skips it automatically. A human updates, fixes, or disarms that PR.
- Log and comment strings in `bin/pr-triage` and `bin/pr-cycle` still say this workflow keeps armed PRs current. That now holds for the head of the line only. The wording is left for a follow-up.
- The update-branch merge commit can still make a live `bin/post-plan-now` run exit 3. That hazard is tracked in backlog #1064. It now fires at most once per master move.

## Addendum: post-plan BEHIND cap hands off to the merge line (2026-10-04)

**Original behavior.** `/post-plan` Phase 7 re-rebases a strict-protection PR up to three times while `mergeStateStatus` reads `BEHIND`. When the branch was still BEHIND after the third re-rebase, both the compiled harness (`tools/postplan-harness/runner.py`, `_resolve_behind`) and the Sonnet skill fallback (the skill's Phase 7 file (retired 2026-10-19), the ceiling block) disabled auto-merge and reported the PR as blocked for a human. The rationale was that an armed PR left BEHIND would wait behind master forever, so the disarm made someone look.

**Live evidence.** On 2026-10-04, during a burndown in which master moved three or more times, #2766 and #2702 both carried READY verdicts and were armed. The cap fired (`phase7: BEHIND cap hit after 3 re-rebases — disarming auto-merge` in each run's `audit.log`), auto-merge was disabled, and both PRs sat open until a human re-armed them by hand. The workflow this ADR describes would have carried both to merge unattended.

**Behavior from today.** At the cap the PR stays armed. The harness logs `phase7: BEHIND cap hit after 3 re-rebases — leaving auto-merge armed; .github/workflows/update-behind-prs.yml (ADR-0081) carries the PR to merge`, leaves `retry_cap` unset, and the run terminates `SHIPPED_ARMED` through the normal path. The skill fallback's ceiling takes the same exit as every other loop exit, so its `On loop exit` re-arm gate runs (prior state `armed` and the conflict flag absent or cleared) and a NOTE names this workflow. The three re-rebases are kept: each one re-watches CI on the rewritten branch.

**Unchanged.** The divergence disarm paths in the harness (`_fail_closed_on_divergence` and the two `disarm=True` call sites inside `_resolve_behind`) still disarm. Phase 6.5 arming conditions are untouched. The skill path still disarms before every rewrite (loop step 2) and re-arms only through the gated `On loop exit`. `_MAX_BEHIND_RETRIES` stays at 3. `RunResult.retry_cap` keeps its `_compute_terminal` precedence as a reserved fail-closed seam with no production writer.

## Addendum: arm-time update goes through the merge line (2026-10-10)

The Unchanged section above says `bin/pr-triage` updates a newly armed BEHIND PR once at arm time, so it adds no per-merge fan-out. That held for a PR armed once. It broke because `bin/pr-cycle` calls `bin/pr-triage --arm` at the end of every run, and the ARMABLE bucket includes PRs that are already armed. Each run re-armed every green PR and called update-branch on every BEHIND one.

**Live evidence.** On 2026-10-10 the pr-cycle runs updated 10, 13, 11, 7, 6, 8 and 12 PRs in single bursts, counted from the `updated branch on` lines in each run's `triage.txt`. The 18:05 PDT burst updated 12 PRs in under a minute. Each update started a full CI round. The head of the line, #3084, then waited behind those runs for runners.

**Behavior from today.** `--arm` arms every ARMABLE PR as before. A BEHIND PR is no longer updated inside the arm loop. When the loop armed at least one BEHIND PR, `bin/pr-triage` runs `bin/merge-line-watch --once` one time after the loop. That pass updates the head of the line only, using the same selector as `.github/workflows/update-behind-prs.yml`. A failed pass exits 1 and leaves every PR armed for the workflow's next run.

## Addendum: post-plan-running skip and stacked update-branch absorption (2026-10-11)

PR #3022 showed two update-branch merges landing on a PR while `bin/post-plan-now` was running on it. The cron line pushed one merge and a later tick or the PR-page button pushed a second on top. Post-plan's remote-head reconcile accepted one update-branch merge on the sha it pushed, so the second left the run diverged and Phase 7 failed closed.

Two changes close the gap.

**Prevention.** `bin/merge-line-select` treats a PR carrying the `post-plan-running` label as skipped with reason `running`. The label marks a live run (`bin/post-plan-now` adds it at start and removes it at exit). Precedence is `running`, then `red`, then `dirty`. In line mode the next PR becomes the head. In `--pr` dispatch mode the selector returns `action=none`. The workflow's notice step logs a `::notice::` for `running` and posts no sticky comment, and a running PR is left out of `clear`. The live query now selects `labels`; a snapshot without labels reads as unlabeled.

**Absorption.** The PR-page "Update branch" button can still push mid-run, so prevention alone is incomplete. `update_branch_merge_equivalent` in `tools/postplan-harness/harness/gitutil.py` now walks first parents from the remote head down to the sha the harness pushed. Every commit on that walk must be a two-parent merge whose second parent is an ancestor of `origin/master` and whose tree equals the clean `git merge-tree --write-tree` result. The walk stops at `UPDATE_BRANCH_MERGE_CHAIN_CAP` (10) merges. Any failing arm, git error, timeout, or an over-cap chain leaves the run diverged. The tree-equivalent and patch-series checks are unchanged.

## Addendum - PR Fast-Canary retired (2026-10-22)

The Decision bullet saying `pr-canary.yml` covers the armed line via `bin/merge-line-select --list` no longer holds. The workflow, `bin/pr-canary-check` (example), and its test were removed. Its jobs always exited 0 and only posted an advisory sticky comment that nothing read, while `update-behind-prs.yml` already brings the head PR up to date and its full required CI runs. `--list` stays in the selector but has no caller now.

## Addendum: hotfix lane (2026-10-26)


A PR labeled `hotfix` now sorts ahead of every other armed PR in the merge line. The 2026-09-29 addendum's order by arm time, oldest first, now holds within the hotfix group and within the group behind it. The decision, the dispatch workflow, and the label audit are recorded in ADR-0223, `ibl5/docs/decisions/0223-hotfix-merge-lane.md`.

## Addendum: restart the merge line when its head settles (2026-11-03)

**Incident.** On 2026-11-03 master moved at 20:08Z and the push pass ran. The selector returned `head=3703` and `action=wait` because that PR's checks were still running. The PR then went red. No later event re-ran the selector, so four armed green PRs sat BEHIND for over an hour. The cron backstop (`7,22,37,52 * * * *`) is best-effort, and GitHub dropped most of its runs that day. Real runs landed about 8 hours apart.

**Decision.** The settle path restarts the line. `.github/workflows/all-checks-settled.yml` passes `--line-dispatch=update-behind-prs.yml` to `bin/settle-pr-status`. Before it posts a `success` or `failure` verdict, the script dispatches one head-of-line pass of `.github/workflows/update-behind-prs.yml` when all three of these hold:

1. This post changes the `All checks settled` state on that head SHA. A repeat of the same terminal state dispatches nothing.
2. The PR is in the armed line that `bin/merge-line-select --list` prints.
3. The PR sits at or ahead of the selector's current `head=` in line order, so every armed PR ahead of it is skipped as dirty, red, or running.

The pass carries one input, `settle=true`, and no PR number. It runs in its own `-settle` concurrency group, so it never cancels a push pass. It keeps the bot-commit wait and the 20-attempt UNKNOWN window, as the hotfix pass does. The selector stays the only decider. Each pass still updates at most one PR, and a PR labeled `post-plan-running` stays skipped.

**Failure handling.** A pending verdict, an unarmed PR, a PR behind the head, a failed read, and a failed dispatch each log a `LINE:` line. None of them changes the posted status or the job's exit code. Read and dispatch failures print as `::warning::` so they show on the run. The cron pass remains the backstop.

**Loop freedom.** A dispatch needs a new terminal state on one head SHA. Only check completions move that state, and a repeat of the same state dispatches nothing. The dispatched pass updates at most one PR, and only a BEHIND one. That update makes a new head SHA. Its checks run, and their settles can dispatch one more pass. That pass finds the updated PR current with master, so it does not update it. If the updated PR went red instead, the pass moves to the next armed PR, which is the restart this addendum adds. A PR updated onto one master SHA is never BEHIND that SHA again, so with no new master push the chain ends within the length of the line.

**Permissions.** The settle job's `actions` permission rises from read to write. This puts `actions: write` on the workflow that holds `statuses: write`. `.github/workflows/hotfix-dispatch.yml` holds the same grant for the same dispatch, but it holds no `statuses: write`, so it is not a precedent for sharing one token. ADR-0149 (`ibl5/docs/decisions/0149-required-ci-aggregator-all-checks-green.md`, Rejected paragraph) rejected a delayed self-redispatch partly for this pairing. This addendum reverses that part: the dispatch here is a constant body to a different, fixed workflow, and the job checks out master without persisted credentials under `workflow_run`, which always runs master's copy. That argument covers `workflow_run` only. A `workflow_dispatch` of `all-checks-settled.yml` runs the copy on the dispatched ref and its checkout step takes that same ref, so a dispatch from another branch runs that branch's code with this token. Starting one takes write access to the repo. The owner approved the reversal on PR 3730 on 2026-11-05: `actions: write` beside `statuses: write` on `all-checks-settled.yml`, and the matching A4 change in `bin/check-composite-contracts`.

**Gate change.** `bin/check-composite-contracts` A4 used to accept only `statuses` as a write scope on `all-checks-settled.yml`. It now requires exactly `actions statuses`. The check is an exact match. `bin/test-check-composite-contracts` rejects a third write scope and a dropped `actions: write` grant.

**Unchanged.** The cron line, every arming and merge gate, and the verdict `bin/check-pr-checks-green` computes. There is still no GitHub merge queue.

## Addendum: coalesce sleep removed (2026-11-08)

Push passes of `.github/workflows/update-behind-prs.yml` no longer run the `Coalesce a burst of master merges` step. That step slept 300 seconds before the bot-commit wait. The `PUSH_COALESCE_SECONDS` bullet in the Decision and the head-of-line addendum's coalesce wording describe the old step. Read them as history.

**Why the sleep went.** The sleep was built for the burst storm, when every armed PR was updated on each merge. Since the head-of-line addendum (2026-09-29) a pass updates at most one PR. The bot-commit wait in `bin/lib/master-bot-wait.sh` already holds a push pass until master's `Tests and Analysis` and `Migration Safety` runs finish. A second master merge still cancels a running pass through `cancel-in-progress`. Measured over the week before this change: 121 push passes, each spending 5.0 minutes in the sleep and a median 2.2 minutes in the bot wait, and 12 of them updated a PR. Master is `strict: true`, so landings are serial and the sleep added five minutes to every cycle of the merge line.

**The case the sleep still covered.** A merge that touches none of the paths `tests.yml` or `migration-safety.yml` trigger on starts neither bot workflow, so the bot wait returns at once. That held for 4 of the 12 most recent push SHAs that started a pass, sampled on 2026-11-08. With no sleep, such a pass updates the head right away. If a second merge lands within minutes, that head update's CI run is wasted. Under `strict: true` a second PR can land that fast only through an admin merge or the hotfix lane, so the cost is rare and bounded at one CI run.

**Why the step was removed outright.** On 8 sampled SHAs the `Tests and Analysis` run had the same `created_at` second as the `Update BEHIND PRs` run, and the bot wait counts a queued run as open. A short delay that lets GitHub list the run buys nothing. A 30 to 60 second sleep was considered and dropped for that reason.

**Unchanged.** `timeout-minutes: 60`, the 45-minute bot-wait cap, the 20-attempt UNKNOWN retry window, the schedule and dispatch paths, and the one-PR-per-pass rule.

## Addendum: the human-signoff re-settle forces the restart (2026-11-29)

**Gap.** `human-signoff` is in the `--ignore` list, so its verdict never changes `All checks settled`. A signoff that turned green after that context was already green dispatched nothing. Backlog issue 1990 records the gap.

**Change.** The re-settle step in `.github/workflows/human-signoff.yml` passes `--line-dispatch-force` to `bin/settle-pr-status` when its gate state is `success`. With the flag, a repeat of the same terminal state still dispatches. Condition 1 of the 2026-11-03 head-of-line addendum still holds for `.github/workflows/all-checks-settled.yml`, which does not pass the flag. Conditions 2 and 3 hold for both callers.

**Loop freedom.** A forced dispatch needs a `human-signoff` run that ends in `success`. The dispatched pass can start a new run only by updating a BEHIND PR, which requires that master has moved. Each run adds at most one settle pass.

## Addendum: a resolved review thread restarts the merge line (2026-12-03)

**Gap.** `bin/merge-line-select` skips an armed PR that has an open review thread and gives `threads` as the reason. GitHub Actions has no event that fires when a thread resolves. Backlog issue 2147 records the wait.

**Tooling resolve.** `resolve_review_finding` in `bin/lib/post-review-findings.sh` dispatches a settle pass when it closes the last open thread on an armed PR based on master. A failed dispatch prints a line to stderr and leaves the resolve output and exit code unchanged.

**UI resolve.** `bin/pr-cycle-tick` runs `bin/merge-line-watch --once` on every tick, ahead of the usage gate. A thread resolved in the UI therefore waits at most one 1800 s interval plus the pass. `bin/merge-line-watch` in loop mode also re-runs its pass every 10 polls while a PR is skipped for threads. A failed tick pass sends one error DM per day. The tick pass skips the master bot-commit wait, as the `bin/pr-triage --arm` pass already does.

## Addendum: a review wait restarts the merge line (2026-12-11)

[ADR-0332](0332-arm-waits-for-pr-review.md) keeps a green head at `pending` until /pr-review covers it, and the selector passes over that PR. The 2026-11-03 head-of-line addendum dispatches nothing on `pending`, so the PRs behind it would wait for the cron pass.

**Change.** `bin/settle-pr-status` also dispatches when it posts a description that opens `REVIEW-WAIT:` or `REVIEW-HOLD:` and the prior status on that head did not. Conditions 2 and 3 still hold. A move between the two prefixes dispatches nothing, and neither does `--line-dispatch-force`.

**Loop freedom.** The dispatched pass changes no status on the waiting head, so it cannot cause a second dispatch there.
