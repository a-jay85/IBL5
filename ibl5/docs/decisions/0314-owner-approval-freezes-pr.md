---
description: An owner approval is final for its head. bin/owner-approve arms at once, post-plan never pushes to an approved branch, and a later fix goes to a stacked PR.
last_verified: 2026-12-02
---

# ADR-0314: An owner approval freezes the PR

**Status:** Accepted
**Date:** 2026-12-02
**Deciders:** Owner

## Context

`bin/owner-approve` used to post the approval, then wait for a READY post-plan verdict, re-fire post-plan, and carry the approval across post-plan's own fix commits through a local ledger. Each step added a way to fail. On PR 4515 the script refused a valid approval: its `git fetch` of the base failed silently, the local `origin/master` was stale, and the three-dot diff against it swept master's commits into the fingerprint. A manual `--finish` minutes later carried. Three queued fixes for the waiter ([backlog#2156](https://github.com/a-jay85/IBL5-backlog/issues/2156), [backlog#2158](https://github.com/a-jay85/IBL5-backlog/issues/2158), [backlog#2192](https://github.com/a-jay85/IBL5-backlog/issues/2192)) each patched one gap and left the rest.

## Decision

An owner approval is final for its head. `bin/owner-approve N "<words>"` reads the PR once, fetches the base and the PR head by explicit refspec the way CI does, records the own-diff fingerprint, posts the approval, adds `human-approved` and arms auto-merge at once. Any failure refuses with one DM. It reads no verdict, and its wait, carry, fix-first, detach and amendment-recording modes are gone.

Post-plan never pushes to an approved branch. `LiveGit.push` in `tools/postplan-harness/harness/adapters/gitad.py` and `bin/postplan-fix` read the label before each push and refuse on an approved PR or an unreadable label. A fix found after the approval goes to the stacked branch `<branch>-after-approval` with its own PR, or to one backlog issue when it cannot stack. CI's `human-approved-fingerprint` job in `.github/workflows/human-signoff.yml` is the only thing that drops an approval: new code in the PR's own diff drops the label and turns auto-merge off.

`bin/test-owner-approve` pins the flow, and its `docs_no_removed_modes` case fails when a doc or caller names a removed mode. `tools/postplan-harness/tests/test_push_frozen.py` pins the push refusal.

## Alternatives Considered

- **Keep the waiter.** Fix its bugs one by one. Rejected because each fix in the queue closed one gap, and the waiter's state (verdict reads, re-fires, ledger links) kept producing new ones.
- **Fix only the stale-base fetch.** Rejected because the false mismatch was one of several ways a valid approval failed to arm.
- **Carry the approval.** Let post-plan keep pushing to an approved PR. Rejected because the carry needed a local ledger no push could prove, and it let unreviewed fix commits merge under the owner's approval.

## Consequences

- Positive: an approval arms in one run, and every failure says so in one DM.
- Positive: the head the owner approved is the head that merges, unless CI drops the approval on new code.
- Negative: a fix post-plan finds after the approval lands on a second PR that needs its own review.
- Negative: an owner who wants a fix before merge must wait to approve until the fix lands.
