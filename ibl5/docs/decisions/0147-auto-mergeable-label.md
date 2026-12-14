---
description: A workflow mirrors "armed and signoff-cleared" onto each open PR as the advisory `auto-mergeable` label, reusing the human-signoff classifier lib.
last_verified: 2026-12-13
owner: ajaynicolas
---

# ADR-0147: Advisory `auto-mergeable` PR Label

**Status:** Accepted
**Date:** 2026-09-29
**Deciders:** ajaynicolas

## Context

A PR merges on its own only when GitHub auto-merge is armed and the human-signoff gate (ADR-0062) is cleared. The PR list shows neither fact. An armed `feat:` PR without `human-approved` looks the same as one that will merge once CI is green, but it will wait forever. Telling them apart meant opening each PR and reading its title and labels.

## Decision

`.github/workflows/auto-mergeable-label.yml` keeps the `auto-mergeable` label in sync on every PR to `master`. The label is present when auto-merge is armed and `hs_pr_cleared` from `bin/lib/human-signoff-classifier.sh` passes. It is removed when either stops holding. The workflow sources the same lib the human-signoff gate uses, so the two cannot drift. The label is advisory: no gate, hook, or script reads it. The sync step carries `continue-on-error: true`, so a label API error cannot add a red check that `bin/lib/pr-armable.sh` would read as a CI failure. Labels applied with `GITHUB_TOKEN` start no new workflow runs, so the toggle cannot loop.

## Addendum — label condition and job skips (2026-11-28) <!-- slop-ok -->

Context described the signoff hold in terms of a `feat:` title. The gate now keys on the diff and the visual-review gallery (`bin/lib/ui-change-classifier.sh`). The Decision applies the label when auto-merge is armed and `hs_pr_cleared` passes. The workflow now calls it with an empty UI verdict, so only an armed PR with `human-approved` gets the label. An armed non-UI PR without `human-approved` still merges and gets no label. The Decision also said no script reads the label. On 2026-11-28 `bin/postplan-fix` compares labels around its fix run and removes an `auto-mergeable` label added during it. Consequences counted a run on each PR event. The job now skips label and edit events that cannot change the result (ADR-0210).

## Addendum — the label means "armed" (2026-12-13) <!-- slop-ok -->

After the 2026-11-28 addendum the label needed `human-approved`, which only UI PRs get. On 2026-12-13, 0 of 28 armed open PRs carried it, so the label showed nothing. The owner chose to make it mean only that GitHub auto-merge is armed. `.github/workflows/auto-mergeable-label.yml` now adds the label when the payload's `auto_merge` is set and removes it when it is not. It runs on `opened`, `reopened`, `synchronize`, `auto_merge_enabled` and `auto_merge_disabled`, on PRs to any base. It no longer checks out the repo, sources `bin/lib/human-signoff-classifier.sh`, or carries the ADR-0210 job skip. A UI PR waiting on the owner also carries `needs-a-human` from `.github/workflows/human-signoff.yml`, so the two labels together show it waits on the owner. The human-signoff write job no longer removes `auto-mergeable` after a revoke (ADR-0311 Bug 2), since a revoke leaves auto-merge armed. Open PRs armed before this change get the label at their next push or arm toggle.

## Alternatives Considered

- Compute it in `bin/pr-triage` only. Rejected because it helps only the local CLI and leaves the GitHub PR list blind.
- Copy the feat/approved test into the workflow. Rejected because a second copy of the classifier can drift from the gate.
- Make the label a gate input. Rejected because any collaborator can toggle a label, so it is not a trustworthy signal.

## Consequences

- Positive: the PR list shows which PRs will merge on their own.
- Negative: one short workflow run on each PR event, including label edits.
- Negative: a merged PR keeps whatever label it had at merge time.

## References

- `.github/workflows/auto-mergeable-label.yml`
- `bin/lib/human-signoff-classifier.sh`
- `bin/lib/pr-armable.sh`
- ADR-0062 (human-signoff gate)
