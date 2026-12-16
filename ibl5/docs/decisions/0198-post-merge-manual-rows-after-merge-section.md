---
description: Truly-manual matrix rows tagged post-merge render under a separate ## After merge PR-body section outside the Phase 6.5 condition (1) window, and a merge workflow job posts them as a checklist comment.
last_verified: 2026-12-14
---

# ADR-0198: Post-merge manual rows move to an After merge section

**Status:** Accepted
**Date:** 2026-10-15
**Deciders:** a-jay85

## Context

Phase 6.5 condition (1) reads the `## Manual Testing` window of the PR body through `pr_manual_testing_clearance` and holds on any unchecked `- [ ]` row. Some Truly-manual rows can only run after merge, such as a launchd job on the live host or a credential only prod holds. PR #3105 carries one such row and is held forever by a condition that cannot be satisfied before merge. The row cannot be dropped either, because the human still owes the check. The clearance parser is shared by two engines and `bin/check-pr-manual-testing`, so teaching it to skip tagged rows would add a new release path inside the gate.

## Decision

A plan row keeps its `Truly-manual` type and adds `post-merge: <reason>` to its location cell. `bin/check-plan` gate `[PM]` requires a reason of at least 15 characters that names an intrinsic slice (scheduling, reachability, credential, live-host state). It rejects the marker on any other row type and on a look-and-feel row.

Both post-plan engines render tagged rows as plain bullets under a separate `## After merge` heading placed after `## Manual Testing`. The heading ends the scan window, so condition (1), its predicate, the sentinel rules and the untagged-row hold are unchanged.

On the merge event, the `after-merge-checklist` job in `.github/workflows/merge-digest-notify.yml` runs `bin/after-merge-checklist` with job-scoped `pull-requests: write`. The script posts one sticky checklist comment (`<!-- after-merge-checklist -->`) and the job sends one #merged Discord message. A re-delivered event posts nothing.

A tagged row still forces `impl_model: opus` and `/plan` gate 14(a), so the human decides the merge. The tag only moves where the row is owed.

## Alternatives Considered

- Teaching `pr_manual_testing_clearance` to skip tagged rows was rejected. It adds a new skip path inside the gate across two engines.
- Carrying the checklist through `bin/post-merge-hook` was rejected. A local git hook has no PR number or body.
- Checkbox bullets in the PR body's `## After merge` section were rejected. The tick path substitutes by `- [ ] **Row N**` id, and a future body scan could count them. The human ticks the boxes in the comment.

## Consequences

- A PR whose only manual rows are post-merge now arms on condition (1) when every other condition clears. The merge hold moves to gate 14(a) and `auto_merge: false`, which the plan author still sets.
- The owed checks arrive as a PR comment plus a DM instead of a stuck PR.
- CI gains one more write-scoped job. Its input is the PR body, which it handles as a file and never interpolates into `run:`.

## Addendum: one #merged message per merge (2026-10-21)

The Decision above says the checklist job "sends one #merged Discord message". ADR-0208 retires that message. The job now only posts the sticky PR comment and emits counts. The single #merged digest carries the directions link and @mentions the owner when a person is needed.

## Update (2026-11-20): plan rows, the prose check, and the auto:mac executor

A plan that leaves an owner step after merge now says so in a `## After merge` section of ADR-0198 rows, numbered after the last matrix row. Gate `[AM]` in `bin/check-plan` fails a plan that holds owner-after-merge prose and no row. The post-plan harness copies the plan's rows into the PR body and rewrites tags fail closed. A tag stays only when it is `manual` or when its `auto:mac` step file exists under `bin/post-merge-steps/` (example). Every other tag, `auto:ci` included, becomes `manual`.

The PR-body check `bin/check-post-merge-recipe` gains a prose check with a waiver, `<!-- after-merge-prose-ok: <15+ chars> -->`. The detector `PMR_PROSE_RE` lives in `bin/lib/post-merge-rows.sh`. Measured on 2026-11-20 with `bin/fixtures/after-merge-prose/measure.sh`: `hits=2 of 250` recent PR bodies and `would-fail=3 of 2746` plans. All five hits are true positives and none is a false positive (`bin/fixtures/after-merge-prose/measurement.txt`).

`bin/post-merge-run` runs `auto:mac` rows on the owner's Mac. The step convention is a tracked regular file at `bin/post-merge-steps/<name>` (example). It receives `--pr <N>`, runs from the main checkout with `CLAUDE_HEADLESS=1`, is idempotent, and exits 0 on success. The PR body supplies only the step name. A name that is not a tracked, non-symlink file under that directory is reported as `unknown-step`.

`bin/pr-cycle-tick` triggers the sweep ahead of its usage gate, because the sweep spends no Claude. The first run records a `since` time under `$HOME/.ibl5-post-merge-run`, so earlier merges are never back-filled. A merge commit that has not reached the checkout stays pending for 24 hours, then sends one `checkout-behind` DM.

The merge digest runs at merge time, before the Mac has run anything, so it cannot know `auto:mac` outcomes. The executor owns them and sends one DM per failing PR. The digest's `--auto-failed-count 0` now covers `auto:ci` failures only.

This update is the decision record for `bin/post-merge-run` and `bin/test-post-merge-run`.

## Update (2026-11-28): the agent-row step

A row tagged `[auto:mac agent-row]` now lets a Claude session on the owner's Mac do an edit to the memory dir after merge.

- `bin/post-merge-run` now exports `PMR_ROW=<N>` to each step. The argv stays `--pr <N>`.
- `bin/post-merge-steps/agent-row` is the one step that reads its own row text. It reads the text from the merged PR body through `gh api`. It does so only after the PR passes the merged, owner-author, same-repo and checklist-match checks. It then passes that text to the session as data in the prompt.
- The session writes only to a copy of the memory dir. The step copies back only the `.md` edits that it has validated.
- Every failure exits nonzero and reaches the existing failure DM.
- Rows that need anything else stay `[manual]`.
- An `agent-row` row starts a Claude session, so `bin/post-merge-run` runs it only when `PMR_USAGE_ZONE` is `normal`. `bin/pr-cycle-tick` reads the usage zone before the sweep and passes it in. In any other zone the row stays pending for a later sweep. Every other step kind still runs in every zone, which narrows the 2026-11-20 statement that the sweep spends no Claude.

## Update (2026-11-30): held agent-row rows expire with a DM

The 2026-11-28 update left a row that the usage zone defers pending, with no trace in the runner's state. `bin/post-merge-run` only lists PRs merged in the last `WINDOW_DAYS` (14) days, so a row held past that window dropped with no DM (backlog issue 2049).

The runner now writes `held/<pr>.row<N>` under its state dir, holding the merge epoch, the first time it defers an agent-row row. A run in the normal zone that runs the row deletes the marker. At the start of each sweep, before the PR loop, the runner expires every held marker whose merge is at least `WINDOW_DAYS` old. It writes the done marker with result `held-expired` and sends the owner the usual failure DM. The DM names the PR, the row number and the step name, and it carries no row text. An expired row never runs automatically afterwards, so the owner runs it by hand. A dry run writes no held marker and expires nothing.

A row that no sweep ever saw still drops with no DM. That happens only when the sweep was paused for the PR's whole window.

## Update (2026-12-07): a step can exit 75 to say it is not ready yet

PR 4562 merged at 00:37Z on 2026-12-04. Its Row 33 ran `approve-dm-prod-teardown`, which polled the bot for about 9 minutes, gave up at 01:02Z, and sent a DM. The main.yml deploy starts only on a push to `production`. That run started at 01:19Z and finished at 01:26Z, 49 minutes after the merge, and the owner then had to run Row 34 by hand.

A step now exits 75 (EX_TEMPFAIL) when the event it waits for has not happened yet. `bin/post-merge-run` writes no done marker and sends no DM for that row, and the next sweep runs the step again. Any step may use the code. agent-row uses 2 to 8 and never 75. The first not-ready exit writes `held/<pr>.row<N>` as `<merge-epoch><TAB><step><TAB>not-ready`. The usage-zone hold still writes the bare merge epoch, and the runner reads a bare-epoch marker as an agent-row row held by the usage zone. When the merge is WINDOW_DAYS old, the sweep writes the done marker `<step><TAB>held-expired` and DMs the owner with the not-ready reason.

`approve-dm-prod-teardown` now requires `--pr`. It asks gh for the PR's merge commit and for the head of the newest successful main.yml run on `production`. It then asks the GitHub compare API whether that head contains the merge, so it never fetches. A gh failure, a missing run, or a compare status other than `ahead` or `identical` exits 75. After the deploy check passes, the step still needs 404 on both bot routes before it deletes the store, because main.yml rebuilds IBLbot only when its own push range touches `ibl5/IBLbot/`. No answer from the bot exits 75. Any other HTTP status exits 1: the bot was not redeployed, and a retry will not change that.

## Update (2026-12-07): one general Claude step, and Claude is the default

On 2026-12-07 the owner widened `bin/post-merge-steps/agent-row` from memory-file edits to any after-merge row. PR 4577 Row 37 showed the need. Claude refused a file delete because the memory-only step gave it no tool for one, and the runner reported only an exit code.

- The step runs one headless Opus 5.5 session (`claude-opus-5-5`) from the main checkout with `--permission-mode bypassPermissions`. A fixed deny list is the floor: `git push`, `gh pr merge`, `gh pr ready`, `bin/owner-approve`, `gh api`, `scp`, `rsync` and `sftp`, plus Edit and Write on the post-merge runner files, `bin/check-*`, `.github/workflows/`, the run state under `~/.ibl5-post-merge-run/` and `~/.claude/settings.json`.
- The deny rules match command prefixes, so they cannot tell a read-only ssh command from a write. The prompt forbids ssh writes. The owner chose to rely on Opus 5.5's judgment there until a failure shows otherwise.
- The runner still checks the PR author, the merge state and the head repo before any session. It fails the row when the main checkout changed, when the session hit a denied tool, or when the last line is not a verdict.
- Claude ends with `AGENT-ROW-VERDICT: done` or `AGENT-ROW-VERDICT: refused: <reason>`. A refusal exits 9, leaves the box open, and prints a `PMR-REASON:` line. The step's exit codes now run from 2 to 9, and it still never exits 75. `bin/post-merge-run` adds the last such line to the failure DM.
- A row with no tag now parses as `[auto:mac agent-row]`. A row stays `[manual]` only when it needs the owner: a taste or preference call, money, a login to an outside account, or a physical action. An untagged row merged before this change has a checklist line with no agent-row suffix, so the step refuses it before any session.
- Gate [AM] no longer requires an agent-row row to name a memory path.

## Update (2026-12-14): a stacked PR is timed from its parent's merge

PR 4766 merged at 19:02Z on 2026-12-13 into the branch of PR 4701, not into master. PR 4701 squash-merged at 01:33Z on 2026-12-14 under a new SHA, so the merge commit of PR 4766 never reached master, though its code did. After 24 hours `bin/post-merge-run` marked its rows 30 to 33 `checkout-behind` and sent a DM. The owner had already done all four by hand.

The runner now reads `headRefName` and `baseRefName` with each merged PR. When a PR's own merge commit is not in HEAD, it looks for its parent: the merged PR whose head branch is this PR's base and that merged at or after it. It follows up to 5 parents. If any merge commit in that chain is in HEAD, the rows run. Otherwise the 24-hour clock runs from the last parent's merge. A PR whose base matches no merged PR in the list keeps the old behavior. So a parent that is still open 24 hours after its child merged still gives `checkout-behind`.
