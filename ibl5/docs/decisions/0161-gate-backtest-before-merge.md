---
description: Changed ship-pipeline gates are replayed against recent merged PRs, and Phase 6.5 condition (17) holds auto-merge when the replay flags clean PRs.
last_verified: 2026-12-02
---

# ADR-0161: Backtest changed gates before they merge

**Status:** Accepted
**Date:** 2026-10-02

## Context

A new gate is tested against the fixtures its author wrote and nothing else. The pipeline review of 2026-10-02 found that 20 of 34 recent fix PRs repaired something merged under 2 days earlier. PR [#2506](https://github.com/a-jay85/IBL5/pull/2506) shipped with the matrix-assertion gate as it stood after [#2465](https://github.com/a-jay85/IBL5/pull/2465), and [#2520](https://github.com/a-jay85/IBL5/pull/2520) then had to suppress 5 token-notation false positives in it. Running a changed gate over the PRs that already merged shows how it would have behaved, before it can block anyone.

## Decision

When a PR adds or changes a `bin/check-*` script, a registered `bin/lib` gate, or a `bin/lib` file a check script sources, post-plan replays that gate against the newest 30 settled merged PRs with `bin/gate-backtest`. It fetches the last 250 merged PRs and skips the unsettled ones, because at the current merge pace the newest 30 are all under 48 hours old and would leave nothing to count. Each replay runs in one reused detached scratch worktree with the candidate gate files overlaid, with a 60 second per-replay timeout and a 900 second total cap. A historical PR is repaired when a later `fix` PR touching an overlapping file merged within 48 hours, clean when it is older than 48 hours and not repaired, and unsettled otherwise. The catch list goes into a marker-delimited PR-body block. Condition (17) holds auto-merge when one gate flags 2 or more clean PRs, when a check script has no replay spec, or when the replay fails, times out, or has fewer than 5 matured replays. CI workflows, hooks, and arming code are recorded as not replayable and never hold. Condition (17) only adds a hold. Replay specs are declared by a `# gate-backtest-argv:` header in the gate file, with a built-in registry for the existing scripts.

## Alternatives Considered

- **Run the gate on the new PR only.** Rejected because: one sample says nothing about the false-flag rate.
- **Hand-written fixtures per gate.** Rejected because: the author writes the fixtures that the gate already passes, which is the gap this closes.
- **Fold the replay into `bin/run-meta-checks-local`.** Rejected because: that script is bounded to fast CI parity and makes no `gh` history calls.

## Consequences

- Positive: a PR that changes no gate pays one `git diff`.
- Positive: a known-noisy gate holds auto-merge before it can block anyone, and the PR body lists which clean PRs it would have flagged.
- Negative: a gate PR pays up to 15 minutes and one `gh pr list` call.
- Negative: a new check script must declare a replay spec or opt out with a reason.
- Negative: the 48 hour window and the threshold of 2 are judgment calls. They live in `tools/postplan-harness/harness/gate_backtest.py` and can be tuned there.

## References

- `bin/gate-backtest`
- `bin/test-gate-backtest`
- `tools/postplan-harness/harness/gate_backtest.py`
- `tools/postplan-harness/harness/gate_backtest_replay.py`
- `tools/postplan-harness/harness/armable.py`

## Addendum — base-ref replay (2026-10-26) <!-- slop-ok -->

The original rule counted every flag on a clean PR. On 2026-10-26 PR [#3520](https://github.com/a-jay85/IBL5/pull/3520) was held because the replay flagged two clean PRs that `origin/master`'s `bin/check-plan` also flags, and every later `bin/check-plan` PR would be held the same way ([backlog#1672](https://github.com/a-jay85/IBL5-backlog/issues/1672)).

The backtest now replays the gate at `merge-base(<base>, <head>)` on the same checkout whenever the changed gate flags. A flag counts toward the threshold only when the base gate does not flag. Pre-existing flags get their own column and line in the block.

Fail-closed rules: a gate absent at base, a base error, a base timeout, a base spec that is not replayable, or an unresolvable base all leave the flag counted. A head timeout still makes the gate UNKNOWN.

The threshold (2), the 30-PR window, and the 48-hour settle time are unchanged. `TOTAL_CAP` rose from 900 to 1200 seconds because base replays share the clock; one `bin/check-plan` replay measured 45 s at plan time.

## Addendum 2026-11-02: candidate-fix overlay

A gate PR that also fixes the condition its gate checks used to be held by its own fix. PR #3493 added check M5 to `bin/check-composite-contracts` and fixed `.github/workflows/mutation-pr.yml` in the same diff. Every settled PR older than #3493 lacked that fix, so the new M5 flagged them all as false flags. The base-gate rerun added by PR #3582 did not help: M5 was new, so the base gate passed.

After a head-gate `flag` on a replay where the base gate did not also flag, the replay now applies the candidate PR's own diff to the historical tree and reruns the head gate once. The diff runs from `merge-base(base, head)` to `head` and excludes the overlaid gate paths and `bin/test-*`. A pass on a `clean` PR is counted as "fixed by the candidate PR" and kept out of the false-flag threshold. It still counts toward the matured-replay minimum, because the replay ran and the gate passed on a tree that carries the fix.

Fail-safe rules:

- A patch that does not apply cleanly (`git apply`, no three-way merge, no fuzz) leaves the flag a false flag.
- Repaired PRs stay catches and unsettled PRs stay unsettled.
- A rerun that errors, times out, or crosses the total cap leaves the flag a false flag.
- The scratch tree is reset to the historical PR's merge commit after every rerun.
- A forced `--gate=<path>@<rev>` replay gets no overlay.

The rendered block gains one list line for these PRs. The table columns and the `gate-backtest-state` line are unchanged, so `bin/lib/pr-armable.sh` reads the block as before.

## Addendum: per-flag base matching and replay edit dates (backlog#1686)

A clean-PR flag counts as pre-existing only when every flagged stdout line of the head gate also appears in the base gate's output on the same tree. A new line on a base-flagged PR counts as a false flag, which closes the hole where a changed gate added a diagnostic that the base gate's own flag hid. The comparison covers the first 500 distinct non-blank lines on each side, When either side reaches 500 distinct lines, every head line counts as new and the PR counts as a false flag. It is an exact line match, so a reworded message counts as new. A result that captured no lines on either side keeps the earlier pre-existing verdict.

Replays of `bin/check-docs` pass the merged PR's pre-squash head as `CHECK_DOCS_EDIT_DATE_REF`, so the edit-date check reads the branch commit dates that CI saw. The squash commit carries the merge-day author date, which used to fail a doc whose branch edit had the earlier `last_verified`. CI never sets the variable. An unknown or absent head falls back to `base..HEAD`. The harness makes one best-effort, time-bounded fetch of pull heads missing from the local object store, and a failed fetch leaves the earlier behavior.

The fix rerun still runs only when the base gate passes. A PR with new lines against a flagging base lands in the false-flag list and never in the fixed-by-candidate list.

## Addendum 2026-11-17: fix rerun on a flagging base

PR [#4036](https://github.com/a-jay85/IBL5/pull/4036) replaces the last paragraph of the addendum above. The fix rerun now also runs when the base gate flags, as long as the head gate prints at least one line the base gate does not print on the same tree. A head flag whose lines all appear in the base output stays pre-existing and gets no rerun.

A clean PR counts as "fixed by the candidate PR" when the fix rerun passes, or when it flags and every line it prints is also a base-gate line. Those PRs stay out of the false-flag threshold. The rendered block lists each PR in the second group on its own line with the count of lines left over. The 500-line cap still applies. When the fix rerun or the base output reaches 500 distinct lines, every fix-rerun line counts as new, so a flagging fix rerun stays a false flag.

## Addendum 2026-12-02: flags from new rules warn instead of hold

Condition (17) no longer holds a PR because a changed gate flagged clean PRs. `compute_verdict` now returns `WARN` when a replay flags clean PRs, and Phase 6.5 arms on `WARN` the same way it arms on `CLEARED`. The PR-body block keeps the replay table and adds a line saying the flags were not counted and why. `bin/gate-backtest` exits 0 on `WARN`.

The base-ref replay (addendum of 2026-10-26) already drops every line the base gate prints. A flag that survives is a line the base gate never printed: a line from a rule the PR adds, a line from a rule the PR rewords, or any line of a brand-new gate. The harness cannot tell a reworded line from a new rule's line without rule ids, so both warn.

From 2026-10-02 to 2026-12-02, condition (17) held 29 PRs for flagging 2 or more clean PRs. 25 modified an existing gate and added rules, 3 added a new gate, and 1 is unknown. 26 of the 29 merged anyway. `bin/check-composite-contracts` (8 PRs, 170 flags) and `bin/check-plan` (14 PRs, 36 flags, 10 of them at exactly 2) caused most of them. Those are the figures of the 2026-12-02 hold report.

The `gh` query for this addendum printed 27 holds. It matches PRs created 2026-10-02 to 2026-12-02 whose current body holds a `HELD` state line and a `flagged N clean PRs` reason. It misses a PR whose body a later run rewrote, such as [#4155](https://github.com/a-jay85/IBL5/pull/4155), whose body now reads `CLEARED`. Of the 27, 24 modified a gate, 2 added one, and 1 is unknown. 26 merged and 1 closed. `bin/check-composite-contracts` printed 8 PRs with 150 flags, and `bin/check-plan` printed 13 PRs with 34 flags, 9 of them at exactly 2.

| PR | Gate | Added or modified | Flags | Old | New |
|----|------|-------------------|-------|-----|-----|
| [#2937](https://github.com/a-jay85/IBL5/pull/2937) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#2948](https://github.com/a-jay85/IBL5/pull/2948) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#2999](https://github.com/a-jay85/IBL5/pull/2999) | `bin/check-rules-byte-budget` | modified | 19 | HELD | WARN |
| [#3138](https://github.com/a-jay85/IBL5/pull/3138) | `bin/check-composite-contracts` | modified | 4 | HELD | WARN |
| [#3182](https://github.com/a-jay85/IBL5/pull/3182) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#3262](https://github.com/a-jay85/IBL5/pull/3262) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#3264](https://github.com/a-jay85/IBL5/pull/3264) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#3267](https://github.com/a-jay85/IBL5/pull/3267) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#3374](https://github.com/a-jay85/IBL5/pull/3374) | `bin/check-plan` | modified | 4 | HELD | WARN |
| [#3382](https://github.com/a-jay85/IBL5/pull/3382) | `bin/check-plan` | modified | 4 | HELD | WARN |
| [#3425](https://github.com/a-jay85/IBL5/pull/3425) | `bin/check-composite-contracts` | modified | 28 | HELD | WARN |
| [#3442](https://github.com/a-jay85/IBL5/pull/3442) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#3451](https://github.com/a-jay85/IBL5/pull/3451) | `bin/check-composite-contracts` | modified | 16 | HELD | WARN |
| [#3458](https://github.com/a-jay85/IBL5/pull/3458) | `bin/check-docs` | modified | 2 | HELD | WARN |
| [#3459](https://github.com/a-jay85/IBL5/pull/3459) | `bin/check-composite-contracts` | modified | 16 | HELD | WARN |
| [#3493](https://github.com/a-jay85/IBL5/pull/3493) | `bin/check-composite-contracts` | modified | 28 | HELD | WARN |
| [#3520](https://github.com/a-jay85/IBL5/pull/3520) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#3572](https://github.com/a-jay85/IBL5/pull/3572) | `bin/check-plan` | modified | 2 | HELD | WARN |
| [#3673](https://github.com/a-jay85/IBL5/pull/3673) | `bin/check-composite-contracts` | modified | 28 | HELD | WARN |
| [#3718](https://github.com/a-jay85/IBL5/pull/3718) | `bin/check-composite-contracts` | modified | 2 | HELD | WARN |
| [#3891](https://github.com/a-jay85/IBL5/pull/3891) | `bin/check-workflow-run-interpolation` | modified | 7 | HELD | WARN |
| [#3954](https://github.com/a-jay85/IBL5/pull/3954) | `bin/check-plan` | modified | 3 | HELD | WARN |
| [#4001](https://github.com/a-jay85/IBL5/pull/4001) | `bin/check-loop-stdin-consumed-by-child` | added | 29 | HELD | WARN |
| [#4010](https://github.com/a-jay85/IBL5/pull/4010) | `bin/check-design-system` | added | 25 | HELD | WARN |
| [#4028](https://github.com/a-jay85/IBL5/pull/4028) | `bin/check-composite-contracts` | modified | 28 | HELD | WARN |
| [#4088](https://github.com/a-jay85/IBL5/pull/4088) | `bin/check-plan` | modified | 5 | HELD | WARN |
| [#4202](https://github.com/a-jay85/IBL5/pull/4202) | `bin/check-replay-spec-registry-additions` (example) | unknown | 2 | HELD | WARN |

The report records no matured counts, so this table leaves that column out. A row whose run had fewer than 5 matured replays would now read `UNKNOWN` and still hold. [#4202](https://github.com/a-jay85/IBL5/pull/4202) closed without merging, and its gate never reached `master`, so the table marks it unknown.

Holds that remain: a changed gate with no replay spec is `HELD`. A runner failure, a replay error or timeout, and a gate replayed on fewer than 5 matured PRs are `UNKNOWN`. The thin-sample check runs before the `WARN` check, so a flagging gate with a thin sample still holds. `FALSE_FLAG_THRESHOLD` is deleted, and one uncounted flag is enough for `WARN`.

Accepted loss: [#4155](https://github.com/a-jay85/IBL5/pull/4155) added `bin/check-adr-append-only`, and its 2 flags were a real catch. Under this addendum that PR shows `WARN` and merges without the owner. The owner chose this on 2026-12-02 over making the whole replay warn-only and over cutting `bin/check-composite-contracts`.
