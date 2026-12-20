---
description: Weekly script and T3 task that count the trunk trial's clash reds, production lag, label removals and arm-to-merge times and DM them to the owner.
last_verified: 2026-12-20
---

# ADR-0348: Weekly trunk trial stats DM

**Status:** Accepted
**Date:** 2026-12-13

## Context

[backlog#2334](https://github.com/a-jay85/IBL5-backlog/issues/2334) runs a two-week trial of merging to master under a new rule. The stop rule is to roll back after two or more clash reds in one week, or after production lags master by more than 12 hours once. A clash red is a red master run caused by two changes that each passed on their own. The trial is judged against a baseline week, and nothing in the repo counted these figures week by week.

## Decision

Add `bin/trunk-trial-stats`, a standalone script that calls no model. It stays apart from `bin/automouse/comprehension-digest`, which calls a model and posts a GM brief to #reviews. The script DMs the owner the week's four counts, the baseline row and a verdict. `bin/test-trunk-trial-stats` covers it with recorded fixtures under `bin/fixtures/trunk-trial/`, and `.github/workflows/harness-legs.txt` runs that harness in CI.

The counting rules:

1. A red master run counts as a possible clash unless one of three exclusions applies: the run was cancelled, a re-run of the same run went green, or every failing job also failed on the PR head.
2. Production lag is the longest stretch during which master held a green commit that production lacked. A stretch counts from where it opened, even before the window starts, so a split across two weeks cannot hide a breach of the 12 hour limit.
3. Label removals are `human-approved` removals by a bot inside the window, across every PR updated since the window start.
4. Arm-to-merge is the median time from a PR's first auto-merge arm to its merge, split by the number of branch updates. A branch update is a two-parent commit that merges master into the branch.

Two choices go with the rules:

- The report prints two arm-to-merge lines. One counts updates after the arm, which is what the trial asks. The other counts updates at any time, which is what the baseline counted.
- The lag of green commits trips the stop rule. The lag of any master commit prints beside it for information.

The baseline figures live in the script's `BASELINE` constant.

## Consequences

- On the baseline week the three exclusions clear none of the 11 red runs. The script therefore reports 11 possible clashes and "rollback rule tripped" where a human counted 0 clash reds. Each listed run still needs a person to check it.
- A rebase drops the older master-merge commits from a PR timeline, so the update count can read low.

## Install

Create a T3 scheduled task with these settings:

- Title: `Weekly trunk trial stats`
- Schedule: Sundays at 09:50 local time
- Workspace: `{"type":"worktree","baseRef":"master","startFromOrigin":true}`
- `bindToCurrentThread: false`
- Prompt, verbatim:

```
Weekly trunk trial stats (a-jay85/IBL5-backlog#2334).
1. Run: gh issue view 2334 -R a-jay85/IBL5-backlog --json state --jq .state
   If it prints CLOSED, turn this scheduled task off and stop.
2. From the worktree root run: bin/trunk-trial-stats
   It DMs the owner the week's four counts, the baseline row and the verdict.
3. If it exits non-zero it has already sent a DEGRADED DM. Reply with its stderr and stop.
4. Retro: append one line to ~/claude-plans/_scripts/trunk-trial/retro.log with
   today's date, the exit code and the run time in seconds.
```

The owner keeps shell-only jobs in launchd. This one runs in T3 because the request asked for T3.

## Addendum 2026-12-20: new advisories

The first live week printed "rollback rule tripped" with 5 possible clashes, and none was a clash. All 5 were dependency audits that went red because an advisory was published after the PR passed ([backlog#2573](https://github.com/a-jay85/IBL5-backlog/issues/2573)).

Rule 1 gains a fourth exclusion. A red run is excluded when every failing job failed only at its audit step and the pushed commit changed none of the audit's inputs. Those inputs are the composer and bun manifests and lockfiles, `bin/bun-audit-triage`, `.github/workflows/tests.yml` and `.github/actions/`. A commit with 300 or more files stays counted, because the API page may hide a lockfile. The count line prints the number excluded, and each excluded run is still listed.

## Retirement

Once backlog#2334 closes, the task turns itself off. A follow-up PR then deletes the script, the harness, its fixtures and its `harness-legs.txt` line. This ADR stays.

## Baseline dry run

Run on 2026-12-13 with `bin/trunk-trial-stats --dry-run --since=2026-12-04 --until=2026-12-11`. It exited 0 after about 210 seconds.

```
Trunk trial week 2026-12-04..2026-12-11 (UTC), strict=true
Verdict: rollback rule tripped
Possible clash reds: 11 (check by hand). Red master runs: 11. Excluded: 0 cancelled, 0 re-run green, 0 also red on PR head.
Production lag: 2.84 h (longest stretch behind a green master commit; over 12 h trips the rule)
Any-colour lag: 5.22 h (master had a commit production lacked)
human-approved removals by a bot: 10 across 9 PRs
Arm to merge after first arm, median minutes: no update 25 (n=67), one update 128 (n=48), two+ 370 (n=20). Branch updates after arming: 89. Not armed: 2.
Like-for-like with baseline (updates at any time): no update 25 (n=65), one update 145 (n=47), two+ 201 (n=23). Branch updates at any time: 151.
```

The first run counted only `Merge branch 'master' into` commits and reported 93 updates at any time against a baseline of 151. Git also words a master merge as `Merge remote-tracking branch 'origin/master' into` and `Merge origin/master into`. The script now counts all three, and the figure is 151.

The baseline records 7 label removals across 6 PRs, and the script finds 10 across 9. The three extra removals are on PRs [#4689](https://github.com/a-jay85/IBL5/pull/4689), [#4650](https://github.com/a-jay85/IBL5/pull/4650) and [#4657](https://github.com/a-jay85/IBL5/pull/4657). All three happened after 20:00 UTC on 2026-12-11. The likely cause is that the baseline was counted earlier that day.
