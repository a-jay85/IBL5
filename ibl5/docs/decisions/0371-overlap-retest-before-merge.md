---
description: A green PR is held pending when a later master commit changed a file it also changes; a workflow merges master into its branch so CI runs on the real combination.
last_verified: 2026-12-23
---

# ADR-0371: Retest a PR when a merged PR touched the same files

**Status:** Accepted
**Date:** 2026-12-22

## Context

A PR's CI tests GitHub's merge of that PR into master at the moment the run is created. Branch protection has `strict` set to false, so a green result still merges after master moves. PR 5021 changed the type of a constructor argument in `TradeAcceptController`. PR 5023 added tests that used the old type. Each was green alone, and both merged. Master was red from 2026-12-22T22:02Z to about 2026-12-23T01:23Z, until PR 5029 fixed it. Git saw no conflict.

## Decision

Hold the required `All checks settled` status pending (`OVERLAP: ...`) when a master commit that the PR branch does not contain, dated later than the PR's CI base minus 120 seconds, changed a file the PR also changes. The CI base is the earliest `pull_request` run on the head commit. A workflow then merges master into the branch with the update-branch API and `CI_PAT`, so CI runs again. `bin/settle-pr-status` stays the only writer of the status. `.github/workflows/overlap-retest.yml` scans open PRs on each master push and every half hour. The rule lives in `bin/lib/overlap_retest.py`.

Every hold clears by itself:

- The update gives a new head, which is judged afresh.
- After 90 minutes on one head the hold is released (`OVERLAP-RELEASED: expired`).
- After 3 updates of one PR in 24 hours, further overlaps do not hold (`OVERLAP-RELEASED: cap`).
- An unreadable state never holds.
- The repo variable `OVERLAP_RETEST=0` turns the hold off.

The exemptions are these. Each one is logged.

| Exempt | Reason |
|---|---|
| A PR with the `hotfix` label | A fix for red master overlaps the breaking commit by nature and has to land quickly. |
| A PR whose base is not `master` | Its branch is not what master will receive. |
| `ibl5/phpstan-baseline-counts.json` | A generated counter file that its own CI check recomputes. |
| `ibl5/coverage-baseline.json` | A generated counter file that its own CI check recomputes. |

`*.md` files are not exempt. Some checks read rule and skill files.

## Backtest

Planning measurement over 256 PRs merged to master from 2026-12-14 to 2026-12-23T02:43Z. Rule used: PR P counts as held if another PR merged between P's first check-suite creation and P's merge and shares a file. One PR had more than 100 files, so its list was cut short.

| Variant | Held PRs | Overlapping merge pairs | 5023 held |
|---|---|---|---|
| All files | 20 (7.8%) | 23 | yes |
| Skip `*.md` | 16 (6.2%) | 18 | yes |
| Also skip `.claude/`, `ibl5/docs/`, baselines, images and snapshots | 16 (6.2%) | 18 | yes |

Re-measured on 2026-12-22 with the shipped rule (`bin/lib/overlap_retest.py backtest`): PR P counts as held if a PR merged before P, dated later than P's first `pull_request` run minus 120 seconds, changed a file P changes. Over 255 PRs from the same window, 20 were held (7.8%) across 24 pairs. 5023 was held by 5021. 5021 was not held. 7.8% is under the 25% line at which `*.md` would have been exempted.

## Remaining race

- A PR whose own CI is still running is stopped. The gate reads master at that moment. Only the few seconds between that read and GitHub's merge remain.
- A PR that is already green and waits on a label, a review thread or arming is stopped only after the push scan has run. That takes about 10 to 60 seconds, and minutes when the runner queue is full. If its last blocker clears inside that window, it merges untested.
- Two PRs merged within a few seconds of each other cannot be stopped.
- A merge made under `GITHUB_TOKEN` starts no push run, so only the half-hour cron covers it. GitHub can delay cron.

## Alternatives Considered

- **Set `strict` back to true**: every merge retests every open PR. Rejected because: it uses up the 20-job limit and ends the trunk trial.
- **GitHub merge queue**: Rejected because: the repo is on a free personal account.
- **A limit on how old a green result may be**: Rejected for now because: it retests PRs that share nothing. It stays the named fallback.
- **Rerun CI without a new commit**: Rejected because: a rerun reuses the original merge commit.

## Consequences

- Positive: a clash between two PRs that edit one file is caught before the second merges.
- Positive: the review marker, the slim-review verdict and the `human-approved` label follow a fingerprint of the PR's own diff, so a clean master merge keeps all three.
- Negative: about one extra CI run for each held PR.
- Negative: the fingerprint includes 3 lines of context. When the other PR edited within 3 lines of this PR's change, the PR needs a fresh review.
- Negative: an update can bring in a master break that is not yet known to be red.
- Negative: if master stays red for more than 90 minutes, a held PR is released without a retest.
- Negative: after an expiry, later overlaps on that same head are not held.
- Negative: the settle job's shallow clone treats a branch more than 500 commits behind as unreadable. The scan uses a full clone and still covers it.
- Negative: an update can land while an agent is pushing to the same branch. That push then needs a rebase.
- Negative: a fork PR, or an expired `CI_PAT`, is released at 90 minutes without a retest.
- Negative: both jobs in `.github/workflows/overlap-retest.yml` report success when their script fails, because their check runs land on master's head and a red one would block promotion to production. A failure shows only as a warning on the run.
- Clashes between PRs that share no file are not covered.

## Trunk trial

This is part of the trunk trial (a-jay85/IBL5-backlog#2334, ADR-0149, ADR-0348). `strict` stays false. From the landing date, stop rule 2 measures trunk merging plus this retest. `bin/trunk-trial-stats` keeps its update totals and reports overlap retests on their own line.

## References

- `bin/settle-pr-status`
- `bin/lib/overlap_retest.py`
- `bin/lib/overlap-retest.sh`
- `bin/overlap-update-branch`
- `bin/test-overlap-retest`
- `.github/workflows/overlap-retest.yml`
