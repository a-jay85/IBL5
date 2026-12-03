---
description: "A workflow_run workflow that cancels in progress must lead its concurrency group with the head SHA and, at workflow level, the trigger event."
last_verified: 2026-12-03
---

# ADR-0322: Key workflow_run concurrency groups on head SHA and trigger event

**Status:** Accepted
**Date:** 2026-12-03

## Context

PR #3425 shipped two coarse concurrency groups in `.github/workflows/all-checks-settled.yml` (commits 6933fdd and 9c30504). GitHub applies workflow-level concurrency before the job `if:`, so a sibling run that the job skipped cancelled the live settle. A late event for an old head also cancelled the run for the new head. The substring test proposed in backlog#1655 misses both groups, because each holds `head_sha` as a fallback and `event` inside every `github.event.*` path.

## Decision

In a workflow whose top-level `on:` names `workflow_run`, every concurrency block whose `cancel-in-progress` is present and not literally `false` must have a group segment whose leading `||` operand is exactly `github.event.workflow_run.head_sha`. A segment is one `${{ }}` expression or one `format()` argument. A workflow-level block must also have a segment led by `github.event.workflow_run.event`. A job-level block needs only the head segment, because a job skipped by `if:` never joins its group. `github.sha` never counts. A concurrency block the gate cannot read fails. The `human-signoff` job in `.github/workflows/human-signoff.yml` is allowlisted against its exact group string, and a changed group or a stale entry fails. `bin/check-workflow-concurrency-key` enforces this in the `static-guards` job.

## Alternatives Considered

- **Substring test for `head_sha` and `event`.** Rejected because both historical groups pass it.
- **Require both dimensions on job-level blocks.** Rejected because a skipped job never joins its group.
- **Rewrite the `human-signoff` group to fit the rule.** Rejected because its per-run stale suffix already stops an old head from cancelling the current run.

## Consequences

- Positive: a new `workflow_run` workflow with a coarse key fails CI.
- Negative: any edit to the `human-signoff` group needs a fresh review of the exemption in the gate.
- Negative: workflows without a `workflow_run` trigger are out of scope.

## References

- `bin/check-workflow-concurrency-key`
- `bin/test-check-workflow-concurrency-key`
- `.github/workflows/tests.yml`
- `.github/workflows/all-checks-settled.yml`
- `.github/workflows/human-signoff.yml`
