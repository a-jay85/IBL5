---
description: ADR-0384. The human-signoff gate does all its writes after the verdict in one job, and bin/test-human-signoff-write-job checks that job's conditions, token scopes, queue waits and late-run behavior.
last_verified: 2027-01-01
---

# ADR-0384: One write job for the human-signoff gate, with its own self-test

**Status:** Accepted
**Date:** 2027-01-01
**Deciders:** backlog#3039 plan

## Context

On 2027-01-01 the human-signoff gate removed `human-approved` from PRs that the owner had approved ([backlog#3039](https://github.com/a-jay85/IBL5-backlog/issues/3039)). Runner queues were hours long. Three jobs wrote after the verdict, and each one waited for its own runner. One of them revoked a label on a reading that was 51 minutes old. The 2027-01-01 update in [ADR-0062](0062-human-signoff-gate-for-feature-prs.md) has the run IDs and the full cause.

## Decision

The `post-status` job of `.github/workflows/human-signoff.yml` does every write that follows the verdict, except the status that the evaluate job posts itself. Each step that moved in keeps the condition of its old job. Before a revoke, the write step reads the live PR head again, and a run of an older head removes nothing. The evaluate job stays separate and gets no issue or pull request write, because it fetches PR head objects.

`bin/test-human-signoff-write-job` checks this in CI, through `.github/workflows/harness-legs.txt`. It reads the real conditions, permissions and step bodies from the workflow. It compares the merged job with the three old jobs, counts queue waits and runner jobs, pins the token scopes, and runs the write step on late, moved and broken reads.

## Alternatives Considered

- Move the writes into the evaluate job as well. Rejected because a job that handles PR head objects would then hold issue and pull request write.
- Start the gate on `completed` instead of `requested`. Rejected because an old success would stay live for longer after the owner removes the label, and an approval would still wait in three queues.
- Use a fingerprint that ignores whitespace. Rejected because it loosens the gate.

## Consequences

- Positive: an approval uses four runner jobs instead of six, and waits in three queues in a row instead of four.
- Positive: a late run of an older head cannot remove an approval when the live-head read works.
- Negative: one job now holds the union of the three old grants, so each of its steps runs with more access than it had before.
- Negative: a failed live-head read goes on to the older drop checks, which can still revoke.
- Negative: a newer head can stay pending until the settle sweep dispatches the gate, and the owner then has to approve again.
- Negative: the self-test finds steps by name, so a renamed step needs an edit in the test too.

## References

- `.github/workflows/human-signoff.yml`
- `.github/workflows/harness-legs.txt`
- `bin/test-human-signoff-write-job`
- `bin/test-human-signoff-classifier`
- `bin/lib/human-signoff-classifier.sh`
- `bin/check-composite-contracts`
- `bin/settle-pr-status`
