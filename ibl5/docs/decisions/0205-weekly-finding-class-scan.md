---
description: Weekly scheduled scan that clusters recurring PR review findings and files one backlog issue per class proposing a static check.
last_verified: 2026-12-27
---

# ADR-0205: Weekly scan of recurring PR review finding classes

**Status:** Accepted
**Date:** 2026-10-20

**Amended 2026-11-01 (trigger).** The weekly schedule now lives in a T3 scheduled task on the owner's Mac, titled "Weekly finding-class scan", which fires Sundays at 09:15 local time. The task runs `bin/finding-class-scan` unchanged. The `com.ibl5.finding-class-scan` launchd job is unloaded and moved from the expected list to the exempt list in `bin/lib/launchd-expected-jobs.sh`. `--install-schedule` and `--uninstall-schedule` still exist, but they are no longer the live trigger.

## Context

Review agents and the owner leave findings on PR threads every week. Some findings repeat across PRs: the ADR-0171 factory violations in [#2800](https://github.com/a-jay85/IBL5/pull/2800), and `claude -p` runs with no timeout whose verdict was parsed from `2>&1` in [#3363](https://github.com/a-jay85/IBL5/pull/3363). Each repeat costs a review round and a fix. A class that recurs is worth a static check that rejects it at write time. A one-off finding is not. Nothing in the repo counts recurrence today, so these classes are found only when someone happens to remember them. ADR-0178 retired retro mining on the condition that any replacement first prove itself on a trial. A dry-run backfill over the full thread history is that trial. ADR-0200 already ruled that a job reading GitHub threads and filing issues has a different trust boundary from one reading repo files.

## Decision

Add `bin/finding-class-scan`, a separate script from `bin/code-slice-review` per the ADR-0200 trust-boundary ruling. It runs weekly from launchd (`com.ibl5.finding-class-scan`, Sunday 09:15 local time, installed from the main checkout only). A T3 scheduled task was rejected. It depends on the T3 app, cannot be emitted as a unit, cannot be pinned by a golden fixture, and `bin/launchd-health-check` does not watch it.

The script pages every PR's review threads, keeps threads opened by the owner or a bot, and asks Sonnet to assign each new thread to a defect class. Thread text is untrusted input. It sits in a nonce-fenced data block, the model has no tools, its output is schema-checked item by item, and thread ids it invents are dropped.

A class becomes a candidate at 2 distinct threads (`FCS_MIN_OCCURRENCES`). Both seed classes have exactly 2 threads inside one PR, so a distinct-PR threshold would miss them. The issue reports the PR count instead. The classifier labels each class `phpstan`, `bin-check`, or `none`. A `none` class is reported in the run summary and DM and is never filed, because burndown cannot build a check for it. There is no per-run cap on issues. Every filable class at the threshold is filed.

Class identity lives in a key marker on the backlog issue, read from open and closed issues each run. A known class with new evidence gets a comment and is never filed twice. A closed issue gets a comment and stays closed. A classifier failure exits 1 with nothing filed. A GitHub write failure stops the run and leaves earlier filings in place. A prose-gate rejection skips that class, files the rest, and exits 1. The watermark moves only after a clean run that is not capped and not narrowed by `--since`. Local state is a cache. Losing it triggers a full backfill that files no duplicate for a class whose key marker is already in the backlog.

`--verify-schedule` proves the job fires under launchd by running a one-off dry-run plist. A merge-triggered watcher installs and verifies the weekly job on the main checkout after merge.

## Alternatives Considered

- **A mode on `bin/code-slice-review`.** One fewer script. Rejected because that job reads repo files, while this one reads third-party thread text. A shared script would mix two trust boundaries (ADR-0200).
- **A T3 scheduled task.** No plist to maintain. Rejected for the reasons in the Decision.
- **A distinct-PR threshold.** Stricter, so fewer false classes. Rejected because both seed classes sit inside one PR and would never be filed.
- **A per-run cap on filed issues.** Limits backlog flooding. Rejected because the threshold and the key-marker dedupe already bound volume, and a cap would silently drop real classes.

## Consequences

- Positive: recurring classes reach burndown as executable issues that name a check to build.
- Positive: the key marker and the evidence marker keep a class from being filed twice, even after local state is lost.
- Negative: weekly Sonnet spend, capped by `--max-budget-usd` per batch and by `FCS_MAX_BATCHES` batches per run. The default ceiling is 40 batches times the per-batch budget.
- Negative: a class the model re-keys can still duplicate once.
- Negative: `bin/launchd-health-check` alerts on the new expected job until the post-merge install runs.
- Negative: the process runs under the owner's account and inherits the ambient `gh` login. The classifier has no tools, which limits what an injected comment can do.

## References

- `bin/finding-class-scan`
- `bin/test-finding-class-scan`
- `bin/code-slice-review`
- `ibl5/docs/decisions/0200-weekly-code-slice-review.md`
- `ibl5/docs/decisions/0178-retire-retro-mine.md`

## Addendum 2026-11-13: hotspot kind

A `none` class whose threads cluster on one file now files as a bug issue, per `ibl5/docs/decisions/0252-finding-class-scan-hotspot-kind.md`. The rest of this ADR stands.

## Addendum 2026-12-13: closed issues reopen

A class with new evidence on an issue closed as completed now reopens the issue and then gets its comment. It reopens only when at least one new thread was opened after the issue closed. A thread older than the close, or one with no date, is late evidence for the old problem and gets the comment alone. The 2026-12-13 run put 24 of its 28 comments on closed issues, where no open list showed them, so a class that came back after its check shipped went unseen. An issue closed as not planned or duplicate still gets the comment and stays closed. The reopen goes first because the comment records the thread ids, and a later run skips ids it has seen. A failed reopen stops the run before the comment, so the next run retries both. The owner picked this fix in backlog issue 2417. This replaces the "stays closed" sentence in the Decision for completed issues only.

## Addendum 2026-12-20: a thread the check already fails does not reopen

The 2026-12-20 run reopened 8 issues closed as completed. Two of them, backlog issues 1607 and 1717, came back on threads where the reviewer reported that a `bin/check-*` gate already failed the PR. The shipped check had caught the problem, so nothing had come back. A thread now does not count toward a reopen when its body names a `bin/check-*` gate in backticks and says it "fails at this head" or that a check or job "is red". The issue still gets the comment. One other new thread opened after the close still reopens it. A hotspot issue ignores this rule, because there the failing script can be the defect. A reviewer who words it another way gets the 2026-12-13 behavior, which is a reopen. This narrows the 2026-12-13 addendum and leaves the rest in place.

## Addendum 2026-12-25: a new class on one PR waits while its fix is in hand

The scan filed backlog issues 2565, 2566 and 2567 for 11 threads. Each issue's threads sat on one merged PR, and that PR had already fixed all of them. The scan now waits before it files a new class whose threads all sit on one PR. It waits while that PR is open. It also waits when every thread is resolved and the last reply on each one, written by the backlog owner or the scan's own login, says the finding was fixed. The class stays in the state file. It files when a thread from a second PR arrives. A thread that was declined, deferred or never answered on a merged PR still files the class.

The resolved flag alone cannot decide this, because GitHub requires every thread to be resolved before a merge here. All 350 threads on the last 300 merged PRs were resolved, and 296 of them had a reply that claims a fix. The scan reads thread state from GitHub at filing time, since the state file only records what it saw first. A failed read stops the run before anything is filed. A thread GitHub no longer has does not hold its class.

The run summary lists each held class on a `held-one-pr:` line, and the DM shows the count. The DM also counts an issue this run reopened as open, where it used to count it as closed. The threshold stays at 2 threads. This narrows the Decision for fixed or open single-PR classes only. Known issues still get comments and reopen as the 2026-12-13 and 2026-12-20 addenda say.

## Addendum 2026-12-27: the batch cap goes from 10 to 40

The 2026-12-27 run found 828 new threads and stopped at the old cap of 600, so 228 threads waited a week and the watermark stayed put. A second busy week would have pushed the wait further out. `FCS_MAX_BATCHES` now defaults to 40, which covers 2,400 threads. The cap stays only to stop a runaway fetch. The owner said on 2026-12-14 that these runs need no cost limit.
