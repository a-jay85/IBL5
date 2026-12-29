---
description: A human-signoff drop re-reads the PR in its write job and holds the revoke while a matching record exists or an approving run is still in flight.
last_verified: 2026-12-28
---

# ADR-0311: Hold a human-signoff drop while the approval is still recording

**Status:** Accepted
**Date:** 2026-12-02

## Context

On 2026-11-30 the owner added `human-approved` to a PR at 21:30:04Z. Two `human-signoff` runs then worked on the same head ([backlog#2157](https://github.com/a-jay85/IBL5-backlog/issues/2157)). The approving run decided `record` at 21:46:11, but its write job sat in the runner queue for 8 minutes and posted the record at 21:54:34. The other run waited the full 20 x 15 s record budget, found no record, and decided `drop` with reason `missing` at 21:51:30. Its write job sat in the queue for 7 minutes and revoked the approval at 21:59:04, four and a half minutes after the record existed.

The delay was runner queue wait, which no repo setting bounds. A longer wait budget only moves the race.

The revoke also left `auto-mergeable` on the PR. The write job removes `human-approved` with `GITHUB_TOKEN`, and a label change made with that token starts no `auto-mergeable-label.yml` run.

## Decision

The write job of a drop run re-reads the PR right before it posts the revoke comment. It calls `hs_drop_hold` in `bin/lib/human-signoff-classifier.sh`, which holds the revoke in two cases:

- rescued: the reason is `missing` or `mismatch`, `human-approved` is still on the PR, and the newest bot record matches this head's fingerprint.
- deferred: the reason is `missing`, and another unfinished `human-signoff` run has this run's display title and started at or after the newest `labeled` event. That run must not be this run, and no bot marker may be newer than that event.

A held drop writes `held=<rescued|deferred>` to the step output and exits 0. It posts no comment, deletes no label, and posts no `human-signoff` status. The `post-status` and `needs-a-human-label` jobs now list the write job in `needs:`. When `held` is set, `needs-a-human-label` exits early, and `post-status` skips its verdict post while its `All checks settled` re-settle step still runs. Their `!cancelled()` guard still lets them run when the write job is skipped or fails.

Every other path revokes as before: a read error, an absent or empty reason, a reason other than `missing` or `mismatch`, a label already gone, a dispatch run (it has no title to match), a lib without `hs_drop_hold`, and a missing lib.

## Status ordering

The drop run's `mark-pending` job posts pending before its evaluate job reads the comments. The drop reaches the hold only because that read found no matching record, so any record that appears later was written after that pending post. `post-status` now waits for the write job in every run, so the approving run's status lands after its own record, and after the drop run's pending. A held drop posts no `human-signoff` status, so the approving run's status stays last on the head.

## Bug 2: auto-mergeable

After a successful `human-approved` DELETE, the write job re-reads the labels and calls `hs_automerge_label_stale`. It wraps the same `hs_pr_cleared "" <labels>` rule that `auto-mergeable-label.yml` applies, so the two rules cannot drift. When `auto-mergeable` is stale, the job deletes it. Any failure there only warns, and the drop stands.

## Accepted gaps

- A `mismatch` drop that reads before the approving run records still revokes. A defer there could hold a real stale-diff revoke.
- A title edited while the approving run is unfinished means no match, and the drop revokes as before.
- The API cannot name the approving run, so a drop can defer to an unfinished run that is not the approver, including a run for another PR with the same title, or to one that never posts a verdict. The head then stays pending until the next PR event or the settle sweep. The deferral itself cannot turn the head green.
- If the approving run's record write fails while a drop defers, the PR can keep the label with no record under a success status until the next PR event. A lone approving run with a failed record write leaves the same state today.
- Two drop runs in flight with no approver can each defer to the other. The head stays pending until the next PR event or the `bin/settle-pr-status` re-dispatch ([ADR-0293](0293-human-signoff-automatic-rerun.md)). That sweep covers a non-draft PR into master whose status has been missing or pending past 120 minutes, dispatches at most twice per head, and waits while any of the newest 100 `human-signoff` runs is unfinished. A dispatch run has no title to match, so it never defers.
- `post-status` now waits for the write job, so a failure status can trail the revoke by the write job's queue wait (7 to 8 minutes in the incident). `mark-pending` already shows pending, so nothing can merge early. Before the revoke, the re-check adds up to five reads (run title, labels, comments, events and runs) and no wait.
- The write job sources the lib from master's tip. A master lib without `hs_drop_hold` emits a warning, revokes without the re-check, and skips the `auto-mergeable` sync.
- The runs list is capped at 1000 results, newest first. A label older than that window drops only completed runs from the list, because unfinished runs are the newest.

## Alternatives Considered

- Raising `HS_AWAIT_ATTEMPTS` was rejected. The delay was runner queue wait, which has no bound a repo setting controls.
- A separate drop-recheck job was rejected. It adds another queue wait before the re-check and another `if:` chain for `post-status`.
- Posting success from the write job on rescue was rejected. It races `post-status` and the approving run's own post, and a success needs the live-label check that only `post-status` runs.
- Finding the approver through the trigger stub runs was rejected. The stubs finish within seconds and carry no link to the PR's evaluate run.

## Why a new ADR

PR #4344 also edits [ADR-0062](0062-human-signoff-gate-for-feature-prs.md), and a second edit there would conflict.

## Verification

The workflow runs from master's copy (#4165), and the write job sources master's lib. This change's own PR CI therefore runs the old workflow and lib and does not exercise the hold. `bin/test-human-signoff-classifier` runs the real write-step body against a stubbed `gh` for each hold and revoke path, and pins the new job wiring.

## References

- `bin/lib/human-signoff-classifier.sh`: `hs_drop_hold` and `hs_automerge_label_stale`.
- `.github/workflows/human-signoff.yml`: the drop-hold point in the write job, its `held` output, and the `HELD` exits in `post-status` and `needs-a-human-label`.
- `.github/workflows/auto-mergeable-label.yml`: the label rule the drop path re-applies.
- `bin/settle-pr-status`: the sweep that re-dispatches a stuck head.
- `bin/test-human-signoff-classifier`: the `drop-hold:`, `am-stale:`, `drop-step:` and `wf:` cases (`HS_ONLY=drophold`).
- [ADR-0062](0062-human-signoff-gate-for-feature-prs.md), [ADR-0293](0293-human-signoff-automatic-rerun.md).

## Addendum (2026-12-13): auto-mergeable label <!-- slop-ok -->

The `auto-mergeable` label now means only that auto-merge is armed. Its workflow no longer reads `human-approved` or skips any event, and the human-signoff write job no longer removes the label after a revoke. See the 2026-12-13 addendum in [ADR-0147](0147-auto-mergeable-label.md).

## Addendum 2026-12-12: a held drop on a newer head (backlog#2250)

The hold has a cross-head case. The owner approves head H1, and an update-branch merge pushes H2 with the same diff. The H2 run drops `missing`, its write job holds the revoke (`rescued` or `deferred`), and it posts no status. The approving run posts only on H1. Before this addendum, H2 stayed pending until the next PR event or the all-checks-settled sweep, up to 120 minutes later. The gate failed closed throughout.

The approving run now closes the gap. Its write job publishes `recorded=true` once the record comment posts. Its post-status job then re-reads the live PR head. When the head moved off H1, it dispatches `human-signoff.yml` from master with `pr_number` and with `head_sha` set to the new head. The dispatched run reads the record, keeps the label, and posts the new head's status.

Three bounds keep the dispatch safe. A dispatch run never defers its drop, so the approving run dispatches only after its record is on the PR, and a skipped or failed record dispatches nothing. Only a `workflow_run` run dispatches, so a dispatched run never dispatches again. The dispatch carries `head_sha`, so the sweep's per-head re-run count and its in-flight check see it. A run with a read-only token, such as a Dependabot-triggered run, cannot dispatch. It warns, and the sweep recovers the head as before.

Premise: the `rescued` path was reproduced on 2026-12-12 with `hs_drop_hold` and a record naming H1. The `deferred` path was read from code only.

## Addendum 2026-12-28: evaluate posts the verdicts that need no write (backlog#2990)

The evaluate job now posts `pass`, `hold` and `keep` itself. The held-drop rule is unchanged. `post-status` still waits for the write job on `drop` and `record`, and it posts nothing when that job held the revoke. The [2026-12-28 update in ADR-0062](0062-human-signoff-gate-for-feature-prs.md) lists who posts each verdict.
