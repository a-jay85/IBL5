---
description: A committed corpus of blame-confirmed bug cases and clean cases scores the post-plan reviewer offline, and bin/check-reviewer-eval requires before/after score lines on any PR that changes the review surface.
last_verified: 2027-01-01
---

# ADR-0201: Reviewer eval corpus and before/after score check

**Status:** Accepted
**Date:** 2026-10-19
**Deciders:** a-jay85

## Context

The post-plan reviewer's prompts, agent definitions, and model pins change often, and nothing measured whether a change found more real bugs or raised more false alarms. `bench/benchmark.py` checks output schema only and has no ground-truth bug locations. Master is a linear squash history, so a past PR's reviewer input is reproducible offline as `git diff <commit>^ <commit>`, and `git blame` on a later fix's removed lines ties a bug back to the PR that introduced it.

## Decision

A committed corpus (`tools/postplan-harness/fixtures/reviewer-eval/corpus.json`) holds confirmed bug cases (introducing commit, fix commit, expected line ranges) and clean cases. A case counts as confirmed only when blame corroborates it, which `bin/reviewer-eval validate` checks in CI. `bin/reviewer-eval run` drives the unchanged `ReviewPhase` with a no-op GitHub adapter and prints one score line carrying a review-surface hash and a corpus digest. `bin/check-reviewer-eval` (example) runs on every PR in `pr-meta-checks.yml`. It does nothing when the surface hash is unchanged. When the hash changes, the PR body must carry before and after score lines that match the base and head hashes and the head corpus digest, show no degraded agent, and show no regression unless a reasoned waiver is present.

## Alternatives Considered

- **Extend `bench/benchmark.py`.** Rejected because schema checks give no recall.
- **A committed score ledger.** Rejected because every surface PR would conflict on it.
- **A nightly cron run.** Rejected because it spends LLM money when there is no change to measure.
- **A post-plan arming condition.** Rejected because it would hold only harness-shipped PRs and leave hand-shipped ones unchecked.

## Consequences

- Negative: a review-surface PR pays for two eval runs. The shared cache makes the base run free when the base surface was already scored.
- Negative: the check trusts that the pasted numbers came from a real run. It binds a claimed score to exact surface and corpus content and cannot prove the run happened.
- Positive: `classify.py` and `schemas.py` sit outside the surface hash, so an edit there needs no score.

## References

- `tools/postplan-harness/harness/reviewer_eval.py`
- `tools/postplan-harness/fixtures/reviewer-eval/corpus.json`
- `bin/reviewer-eval`
- `bin/check-reviewer-eval` (example)
- `.github/workflows/pr-meta-checks.yml`
- `ibl5/docs/reviewer-eval.md` (example)

## Addendum 2026-12-08: scoring the slim seat

ADR-0328 deleted `review.py`, so the eval lost its reviewer. `bin/reviewer-eval run` now scores the `pr-slim-reviewer` seat. For each corpus case it writes the case commit's tree into a temp directory with `git archive`. It copies the current `.claude/agents/pr-slim-reviewer.md` over the old one, then calls `slim_review.run` once on that tree. Only the seat's important items count. A nit never counts, and an item with no line number is never a hit. A degraded seat counts as an errored case. An errored bug case is a miss, and any errored case makes the run exit 1. `run` writes nothing in the repo and is never wired into CI.

The `v=` surface hash now covers the agent def, `slim_review.py` and `MODEL_MAP`. The old `.claude/review-shared` prompt files left the hash. `check-claim` now owes a score when the corpus digest `c=` changes too, so a new case cannot slip in without a fresh score.

The scorer takes each case's category from its first expected path. A `.md` path is docs. A `.php` path is php. A `bin/` path, a `.sh` path or a `.github/workflows/` path is shell. Anything else is other. A docs case confirms by the same blame rule as code. Its fix commit must remove or rewrite the false prose lines, and blame on those lines at the fix's parent must name the case commit. A fix that only adds lines leaves nothing to blame, so that case stays out. `validate` fails when the corpus holds fewer than 2 shell or 1 docs bug case (`CATEGORY_FLOOR`). On 2026-12-08 the corpus held 13 confirmed bug cases: 9 php, 2 shell and 2 docs. It also held 14 clean cases. Blame rejected one shell candidate, which was dropped. `run` prints a `by-category` line after the score line.

CI runs only `validate`, and only when the corpus or the eval code changes. When the review surface changes, `check-claim --advisory` prints a warning annotation and a step-summary line naming the owed score. It always exits 0, so it holds nothing and arms nothing. The advisory mode reads the strict verdict. The zero-baseline softening in plain `check-claim` exists only to keep it from blocking, and the advisory mode never blocks.

No score ledger is committed. A score lives only in the PR body that changed the surface.

The `/pr-review` A and E seats are not scored. They run only inside the interactive skill, and scoring them needs a headless runner that loads the live prompt files. That work is [IBL5-backlog#2303](https://github.com/a-jay85/IBL5-backlog/issues/2303).

This addendum reverses ADR-0328's deletion of the `bin/reviewer-eval` wrapper. The old `check-reviewer-eval` gate script stays deleted.

## Addendum 2026-12-13: weekly corpus growth

A weekly scheduled job grows the corpus from `fix:` commits whose blame points at a merged PR inside `window_days`. Blame corroboration through the same check `validate` runs stays the only way a case becomes confirmed. The job lists a candidate that fails it as skipped and never writes it.

The job adds php and shell cases only. It drops every `.md` range, because a later fix often rewrites a doc line when the code changed (a count, a date), and blame cannot tell that from a false line. Docs cases stay hand-curated. The miner also ignores lines a fix only re-indented, so they never count as bug lines.

The paid `run` fires only in a week that adds at least one case, and the job caps additions at 5 per week. This answers the cost objection to the nightly cron under Alternatives Considered without adding that cron.

The committed per-case baseline file `tools/postplan-harness/fixtures/reviewer-eval/baseline.json` replaces the deleted `ibl5/docs/reviewer-eval.md` (example) as the source `check-claim` reads. It supersedes the 2026-12-08 statement that no score ledger is committed. The job judges a score drop on the case ids the baseline already scored and reports new cases apart.

New cases land through a bot PR that arms auto-merge. That PR still waits on every required check, including the /pr-review done marker from ADR-0332. The late-push review starter on the owner's Mac runs that review.

The job skips a week while the previous bot PR is still open. The job does not grow clean cases.

The weekly run scores new cases first and stops starting reviews after a 90-minute budget, inside a 180-minute job limit. It keeps every case it scored. A new case that errors or runs out of time is left out of that week's PR and listed in its body, so it costs one review a week instead of the whole run. An already-baselined case that errors or is not reached keeps its old baseline entry and never counts as lost. When every new case drops out, the job commits nothing but still alerts on a recall drop in the already-baselined cases. Any errored review sends its own Discord alert, because the job itself stays green.

## Addendum 2026-12-27: alert on any lost case

The weekly job alerts whenever a case the baseline had as a hit comes back as a miss, even when a gained case keeps the net hit count level. The bot PR writes the lost case into the baseline as a miss, so a later run never lists it again.

The score drop itself still compares net hit counts, and a lost case without a drop still exits 0. Each run sends at most one alert about lost cases. Its wording says whether the net count dropped.

The job does not wait for a second miss in a row. Waiting would need extra state in the baseline file and would delay the first alert by at least a week.

## Addendum 2026-12-26: weekly runs reuse saved case results

The weekly job saves each scored review in `case-results.json` beside the corpus and commits it with the bot PR. The next run reuses an entry when the review surface, the eval code that builds the review input, and the case commit are all unchanged and the entry is at most 27 days old. Every case is therefore reviewed again on every fourth weekly run, which keeps the score-drop alert able to see model or CLI drift. Errored reviews are never saved. `bin/reviewer-eval run` never reads the file, because its score lines back claims in PR bodies.

## Addendum 2026-12-26: scoring the /pr-review A and E seats

`bin/reviewer-eval seat` now scores Agent A and Agent E offline. This supersedes the 2026-12-08 sentence that the `/pr-review` A and E seats are not scored.

The route has three commands. `seat run --seat a|e` makes one paid Sonnet call per case, and `--case` smokes one. `seat prompt` prints the assembled prompt for free. `seat parse` reads a saved reply for free. A full run is a hand decision that no workflow makes.

The runner builds each prompt at run time from `.claude/skills/pr-review/SKILL.md` and the agent files it names. A changed prompt table exits 2 before any paid call.

A finding counts when it is new and important. `recall_any` also counts nits and pre-existing findings. No Haiku scoring runs, so `false_alarms` is neither an upper nor a lower bound on what `/pr-review` would post. The live scorer drops some important findings, and it posts a nit as Important when it gives a behavior finding 80 or more. The seats run without Bash or git history, so Agent A's Section 4 is off.

The reply parser reads layout and ignores wording. Text that owns a metadata line is a finding. An entry in the output format with no metadata line makes the case degraded. Any other line that names a file and a line number is `unclear`. The score line counts unclear lines and stderr prints each one. An unclear line never makes a clean case fail. It does degrade a missed bug case when it names the bug's own place, because it can be the hit that lost its metadata line.

A case the live skill would not launch the seat on is `skipped` and leaves the denominator. So does a bug that Agent E's prompt tells it not to report, because every expected place is outside shell, workflow and skill files. On 2026-12-26 Agent E would launch on 4 of the 15 confirmed bug cases. Two of those bugs are in PHP files, so Agent E is scored on 2 cases and its recall moves in 50% steps. Agent A ran on 14 of them. One of those, `table-dropdown-unencoded-param`, has a diff over the 100,000-byte cap. It counts as degraded and as a miss, so a full Agent A run exits 1.

The slim seat's hash, score line, baseline and weekly run are unchanged. `check-claim` does not read a `pr-review-seat` line.

These two lines are smoke runs of one case each, so they are not seat scores. Parser fixes landed after the runs, and the hash now also covers `_review-agents.md` for Agent E. Both move `v=`. Parsing the saved replies again gives the same recall.

```
pr-review-seat seat=e scope=cases v=a7aaced5fc7c c=9bb7ecc56b82 recall=0/1 recall_any=0/1 false_alarms=0 clean_flagged=0/0 skipped=0 degraded=0
pr-review-seat seat=a scope=cases v=191cffe45395 c=9bb7ecc56b82 recall=1/1 recall_any=1/1 false_alarms=0 clean_flagged=0/0 skipped=0 degraded=0
```
