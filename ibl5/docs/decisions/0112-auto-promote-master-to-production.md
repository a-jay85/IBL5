---
description: master fast-forwards to production automatically on all-green CI, gated by the AUTO_PROMOTE_PAUSED repo variable; the push is FF-only and uses CI_PAT.
last_verified: 2026-12-13
---

# ADR-0112: Auto-promote master to production on green CI

**Status:** Accepted
**Date:** 2026-08-23
**Deciders:** ajaynicolas

## Context

Promotion to `production` has been a manual act: the maintainer runs `bin/merge-master-to-prod`, which unshallows the clone if needed, verifies `bin/check-master-ci-green` on master HEAD, fast-forwards `production`, pushes, and prunes merged worktrees. The push updates `production`, which is the trigger for `.github/workflows/main.yml` (`Build and Deploy`) — so *that push is the deploy*. The gate is therefore already fully mechanical; the only human contribution is remembering to run it. The observed cost is latency: green code sits on `master` until someone is at a terminal. A fix that is verified, reviewed, and merged is not a fix until it is deployed.

## Decision

A `workflow_run`-triggered workflow, `.github/workflows/promote-to-production.yml`, fast-forwards `master` to `production` when master HEAD is all-green. Each load-bearing property is explained below, because an undocumented constraint is the first thing a future editor removes:

- **Kill switch:** repo variable `AUTO_PROMOTE_PAUSED`. `1` pauses; unset or anything else runs. Evaluated as `vars.AUTO_PROMOTE_PAUSED != '1'` in the job `if:`, so a paused repo never checks out, never authenticates, and never reaches a push. A *repo variable* rather than a file in the tree, precisely because pausing must not require a PR — the emergency case is "stop deploying, now".

- **Credential:** `secrets.CI_PAT`, never `GITHUB_TOKEN`. The reason is a bug, not a preference: a `GITHUB_TOKEN` push does not start downstream workflows, so it would move the `production` ref and start **no** `Build and Deploy` — the ref says shipped, the site says otherwise, and nothing is red. `permissions: contents: read` is declared deliberately so that a future regression to `GITHUB_TOKEN` fails loudly instead of reproducing that silent state.

- **Push shape:** `git push origin "$SHA:refs/heads/production"` — the *verified SHA*, not the branch name, closing the window between "verified master HEAD" and "pushed master"; plain refspec with no `+` and no force flag of any kind, so a diverged `production` is rejected by the server and the run fails loudly.

- **Green definition:** `bin/check-master-ci-green` with `MIN_REQUIRED_CHECKS=3` and `MAX_WALKBACK=0` — the SHA's own checks or nothing.

- **Self-exclusion:** the promoter's own jobs post check-runs onto the SHA they are evaluating, so they are excluded by exact name via `SKIP_CHECKS`. Without this, the workflow deadlocks on itself and never promotes, ever.

- **Trigger breadth:** all thirteen master-push workflows are listed, because eleven are path-filtered and the two unfiltered ones are fast. Fewer names is not a smaller surface — it is a promoter that only ever looks too early.

- **Provenance guards:** `head_branch == 'master' && head_repository.full_name == github.repository && workflow_run.event == 'push'`, plus a runtime `git merge-base --is-ancestor` re-check in `bin/promote-master-to-production`.

- **Notification:** Discord DM via `.github/actions/notify-discord` on promoted, on paused, and on hard failure — never on the ordinary "not green yet" no-op.

- **`bin/merge-master-to-prod` is retained unchanged as the manual/emergency path**, which is what makes pausing cheap and reversible.

## Alternatives Considered

- **A scheduled `cron` promoter** (e.g. hourly, promote whatever is green). Rejected: it decouples the deploy from the merge that caused it, so a bad merge's blast radius is bounded by a clock instead of by CI, and the DM arrives with no causal commit attached. `workflow_run` promotes *because* this SHA went green.

- **Filtering the trigger on `workflow_run.conclusion == 'success'`.** Rejected: the trigger decides *when to look*, the green check decides *what to trust*. Conclusion-filtering only removes chances to look, and if the last arriving workflow is the one that is skipped or cancelled, the promoter is never invited back for that SHA — a merge that is genuinely green silently never ships.

- **`push` on `master` as the trigger instead of `workflow_run`.** Rejected: it fires before any check exists, so every run sees "checks still running" and exits; there is no second event.

- **Adding `workflow_dispatch` to the new workflow for a manual button.** Rejected: `bin/merge-master-to-prod` already *is* the manual path, and it runs under the maintainer's own credentials. A dispatch trigger would widen the automated-push surface for zero new capability.

- **Granting `permissions: contents: write` "so the push works".** Rejected as actively harmful — see the Decision section; withholding it is the mechanism that converts a credential regression from silent into loud.

- **Automatic/time-based pausing** (e.g. pause overnight, or around backups). Rejected as out of scope and as a false safety: it would add a second, invisible reason for promotion not to happen, competing with the one explicit control the maintainer is meant to trust.

## Consequences

- Positive: merge-to-live latency collapses to CI duration; the deploy is attributable to a specific SHA and announced by DM.
- Positive: the security properties are pinned by a gate, not by review — `bin/check-composite-contracts` fails the PR on a force flag, a `contents: write`, a `GITHUB_TOKEN` push, a missing kill-switch clause, a missing fork guard, a non-zero walkback, or `SKIP_CHECKS`-vs-job-name drift (Phase 5).
- Negative: **a docs-only merge does not self-promote.** Only two check-runs exist on such a SHA at decision time (`Meta checks`, `Scan for committed secrets`), which is below `MIN_REQUIRED_CHECKS=3`, so the promoter fails closed and the change rides the next code merge. This is the intended direction of failure; a maintainer who wants it live now runs `bin/merge-master-to-prod`.
- Negative: any red check on master blocks promotion, including a red `Canary PR (NNNN)` check-run that is unrelated to master's own health. Escape hatch: set `AUTO_PROMOTE_PAUSED=1` and promote manually.
- Negative: one more unattended path holding a PAT that bypasses branch protection. Mitigated by the eight pinned invariants in `bin/check-composite-contracts`, by FF-only pushes (nothing is ever overwritten), and by the fact that the workflow runs no repo-supplied code beyond two `bin/` scripts already in the diff.

## References

- `.github/workflows/promote-to-production.yml`
- `bin/promote-master-to-production`
- `bin/test-promote-master-to-production`
- `bin/check-master-ci-green`
- `bin/merge-master-to-prod`
- `.github/actions/notify-discord`
- `.github/workflows/main.yml`
- `bin/check-composite-contracts`
- `.claude/rules/meta-tooling-bar.md`

## Addendum — Workflow trigger list and merge-master-to-prod wording (2026-09-07)

**Workflow trigger list:** `## Decision` listed `Auto-Rebase PRs` as one of the thirteen master-push workflows. That workflow was retired in PR #1949 and replaced by `.github/workflows/update-behind-prs.yml` (`name: Update BEHIND PRs`). The trigger list in `.github/workflows/promote-to-production.yml` has been corrected to name `Update BEHIND PRs`; the decision's trigger count of thirteen remains accurate.

**`bin/merge-master-to-prod` wording:** `## Decision` reads "retained unchanged as the manual/emergency path". PR #1967 changes the file by 22 lines — one functional line (adding `SKIP_CHECKS` per Phase 1e) plus 21 lines of header prose. The code path the sentence describes is accurate; "unchanged" overstates byte-identity.

## Addendum: Trigger list size (2026-11-06)

The `## Decision` bullet "Trigger breadth" says all thirteen master-push workflows are listed. On 2026-11-06 a `push:` grep over `.github/workflows/` finds fourteen workflows that fire on a master push. `.github/workflows/promote-to-production.yml` lists twelve under `workflow_run.workflows`. `Doc Freshness Audit` and `Mirror CI images` fire on a master push and are outside that list. Whether either one can make the promoter look too early is unverified. A follow-up decides whether they belong in the list. The breadth principle in the original bullet stands.

## Addendum: trigger list covers every master-push workflow (2026-11-16)

The 2026-11-06 addendum counted 14 workflows that run on a master push and 12 names in `workflow_run.workflows`, and left the two unlisted ones to a follow-up. This addendum resolves it.

- `Doc Freshness Audit` and `Mirror CI images` join the list. On a push that changes only Markdown, gitleaks and PR meta checks are the only listed workflows that run. Doc Freshness Audit ran for 16 to 143 seconds on master pushes, inside their range, so it could finish last. The promoter then saw a pending check and exited, and that SHA waited for the next master push. Mirror CI images overlaps the same way on its three paths.
- The list now names all 14 master-push workflows: 2 unfiltered and 12 path-filtered. This count supersedes the figure of thirteen in the Trigger breadth bullet under Decision.
- Both workflows also run on a schedule, Doc Freshness Audit nightly and Mirror CI images weekly. Each scheduled completion starts a promote run that the `workflow_run.event == 'push'` job guard skips. Update BEHIND PRs and Cache Dependencies already start skipped runs the same way, and the cost is one short skipped job per completion.
- Invariant P11 in `bin/check-composite-contracts` now fails CI when the list differs from the set of workflows whose push trigger fires on master, in either direction. An unlisted workflow fails it, and so does a listed name that matches no workflow, which is how the Auto-Rebase rename drifted. `bin/test-check-composite-contracts` covers each trigger form the corpus uses.

## Addendum: 2026-12-11, promotion judges production..SHA

The docs-only reasoning above no longer holds by itself. Commit 43c9b4fda changed only the database backup workflow. Its 106 check-runs were green, so the gate promoted it, and the promotion carried earlier master commits whose Tests and Analysis runs had failed. Commit e99aa4f52 carried 126 check-runs. The gate read the first 100 and missed the red PHP Dependency Audit run.

`bin/check-master-ci-green` now reads every page of check-runs and takes two new inputs. `GATING_WORKFLOWS` lists workflows by the exact `name:` line of each workflow file. `GATING_RANGE_BASE` names the deployed production tip. For each gating workflow, the gate finds the newest commit in `git rev-list --first-parent production..SHA` that has a master push run of it. That run's latest attempt must be completed with conclusion success. A failed, cancelled or running run refuses promotion, and the gate never falls back past it to an older green run. A workflow with no run in the range passes.

`bin/promote-master-to-production` always sets `GATING_RANGE_BASE` to the production tip it read. When `GATING_WORKFLOWS` is empty it falls back to all three gating workflows: Tests and Analysis, E2E Tests and PR meta checks. Invariant P12 in `bin/check-composite-contracts` pins both lines and fails if the workflow sets either input.

A refusal names the red run and three ways forward. Rerun it with `gh run rerun <id>`, merge a commit that starts the workflow, or promote by hand with `bin/merge-master-to-prod`. Rollback is unchanged: set `AUTO_PROMOTE_PAUSED=1`, promote by hand, or revert this change.

The gate cannot tell a workflow that never started from one a path filter skipped. Both read as no run.

The promoter judges the `origin/master` tip on every event, whatever SHA the event names. Each `workflow_run` event names the commit its run was on. When an older commit's slow run finishes last, its event is the final one for that push. Judging that commit stranded every newer commit until the next push, and a rerun of the older run re-judged only the older commit. The event SHA must still be on master. `PR meta checks` runs on every master push, so the promoter also sets `GATING_TIP_WORKFLOWS="PR meta checks"`. That workflow must have a run on the tip itself. Without one, the tip's own push runs have not started, and the gate waits instead of letting the tip ride an older commit's green runs. P12 also requires each gating name to match exactly one workflow `name:` line, so a rename fails CI instead of turning every promotion into a silent exit 2.

## Addendum 2026-12-13: gate errors alert, fixed gating list, check-suite window

- The promoter treats only `bin/check-master-ci-green` exit 1 as "not green" (`outcome=not-green`, exit 0). Any other nonzero exit is a setup or GitHub API error. The promoter reports `outcome=gate-error` and exits 1, so the workflow's failure alert fires. Before this, a disabled or renamed gating workflow stalled promotion with no alert (backlog#2335).
- The promoter hardcodes `GATING_WORKFLOWS`. A blank or comma-only value in the job env used to survive the `:-` fallback and turn the range rule off. Invariant P12 in `bin/check-composite-contracts` pins the literal line and rejects any read of the env var.
- The gate reads up to 30 pages of check-runs. GitHub returns runs from only the 1000 newest check suites on a commit. Past that, the gate lists every suite and fetches the runs of older suites one by one, then judges all runs together. It exits 2 when the suite list is short, more than 500 suites are hidden, or a hidden suite has over 100 runs. A red check in an old suite therefore blocks promotion or raises an alert. It is never dropped.
