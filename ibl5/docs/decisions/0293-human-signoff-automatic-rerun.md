---
description: The cron settle sweep re-runs master's human-signoff gate for a stale PR head, at most twice per head.
last_verified: 2026-11-29
---

# ADR-0293: Automatic re-run of a stale human-signoff gate

**Status:** Accepted
**Date:** 2026-11-29

## Context

A PR head can be left without a current `human-signoff` status, and until now a person re-ran the gate with `gh workflow run human-signoff.yml -f pr_number=N` ([backlog#1962](https://github.com/a-jay85/IBL5-backlog/issues/1962)). The issue names two cases. In the first, the visual-regression (VR) gallery wait times out and the gallery lands later. In the second, a Dependabot-triggered run has a read-only token and its status POST returns 403.

A scan on 2026-11-27 checked both. The Dependabot 403 was not observed after the gate moved to `workflow_run` (ADR-0282): three open Dependabot PRs posted both their pending and final statuses. Five PR heads had a recorded `vr-missing` run, and none of them had a gallery artifact. Of those five, two showed a failure with no gallery, two showed a stuck pending, and one had no status at all.

## Decision

The sweep mode of `bin/settle-pr-status`, which the cron `all-checks-settled-sweep.yml` runs, re-dispatches `human-signoff.yml` for an open PR head. The PR must be a non-draft PR into `master`. Four rules decide whether the head gets a re-run:

1. A head with no `human-signoff` status is re-run when the newest status of any context is older than 120 minutes. A head with no status to age is skipped.
2. A `pending` status last updated more than 120 minutes ago is re-run.
3. A `failure` status is re-run when a non-expired `vr-gallery-json-<head>` artifact was created after it.
4. A `success` or `error` status is never re-run. An `error` means the gate crashed, and a re-run would hide that bug.

The 120 minute wait is longer than the 45 minute gallery wait and the 60 minute evaluate job timeout.

Each head gets at most 2 re-runs. The sweep counts them two ways and takes the larger number. The first count is dispatch runs from the last 30 days titled `human-signoff dispatch pr=<n> head=<sha>`, which the new `run-name:` line renders. The second count is distinct dispatch run IDs in the target URLs of the head's `human-signoff` status history.

The sweep dispatches nothing while any of the newest 100 gate runs is unfinished, because an event-triggered run cannot be tied to a PR from the run list. It also dispatches nothing when a full page of 100 runs reaches back 90 minutes or less. An unreadable read dispatches nothing and makes the sweep exit 2. A bad artifact list or status history blocks that head. A bad run list or dispatch list blocks every head.

The dispatch uses ref `master`, so master's copy of the gate judges the PR. A dispatched run never records an approval, because `hs_eval_approval` records only on a labeled `human-approved` event. It can still drop a stale approval when the fingerprint no longer matches.

No event-driven hook triggers a re-run. The cron sweep is the only automatic trigger. `bin/test-ci-checks-green` pins the sweep rules, and `bin/test-human-signoff-classifier` pins the approval and run-name rules.

## Alternatives Considered

- **New script or workflow.** Rejected because it would repeat the open-PR listing and need a second pin like invariant A7 in `bin/check-composite-contracts`.
- **A hook on E2E completion.** Rejected because it would fire while the event-triggered gate is still running on the same head, and the last status POST wins.
- **Count only the status history.** Rejected because a dispatched run that dies before it posts pending leaves no history, so the sweep could dispatch it forever.
- **A per-head active-run check.** Rejected because event runs do not expose which PR they judge.
- **A shared concurrency group.** Dispatch and event runs would share one group. Rejected because `cancel-in-progress` would then cancel an event run that is doing its job.
- **Re-run only `vr-missing` failures.** Rejected because the status description does not name the verdict reason, and adding it means a riskier edit to the merge gate.

## Consequences

- Positive: a stale head recovers without a person.
- Positive: the sweep needs no new permission. `actions: write` stays its only write scope.
- Negative: a re-run waits for the next sweep. The cron asks for a run every 15 minutes, but the runs observed from 2026-11-22 to 2026-11-27 were 2.6 to 12 hours apart.
- Negative: the global skip trades latency for no race. Busy gate traffic delays every re-run. On 2026-11-29 the newest 100 gate runs spanned about 91 minutes, just over the 90 minute floor, so heavier traffic would block every dispatch until it eases.
- Negative: a held UI head whose first gallery lands after the verdict gets one extra run that returns the same hold.
- Negative: event-run titles now fall back to the triggering run's title.
- Negative: the sweep can pass the bound of 2 if GitHub renders the run title differently and every dispatched run also dies before it posts pending.

## References

- `bin/settle-pr-status`
- `.github/workflows/human-signoff.yml`
- `.github/workflows/all-checks-settled-sweep.yml`
- `bin/lib/human-signoff-classifier.sh`
- `bin/test-ci-checks-green`
- `bin/test-human-signoff-classifier`
- `ibl5/docs/decisions/0062-human-signoff-gate-for-feature-prs.md`
- `ibl5/docs/decisions/0282-human-signoff-trigger-stub-workflow.md`
