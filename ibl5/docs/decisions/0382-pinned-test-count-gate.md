---
description: ADR-0382. bin/check-pinned-test-count fails when a hard-coded test or hard-step count differs from the count its script defines. It counts from the shfmt syntax tree and fails when it cannot count.
last_verified: 2026-12-28
---

# ADR-0382: Check pinned self-test counts against the scripts that own them

**Status:** Accepted
**Date:** 2026-12-28
**Deciders:** backlog#2414 plan

## Context

Some files hard-code how many cases a self-test prints or how many hard steps a runner has. Such a number goes stale when a PR adds a case and leaves the pin alone. In PR #4362 a self-test gained a case while its workflow step still searched for `ALL 7 DB CASES PASSED`. In PR #4482 the pre-push runner gained a 27th hard step while two golden lines in `bin/test-run-meta-checks-local` still said `hard=26`. The runtime checks caught both, but only after the scripts had run. [backlog#2414](https://github.com/a-jay85/IBL5-backlog/issues/2414) asked for a static check that covers both.

## Decision

`bin/check-pinned-test-count` runs in the `static-guards` job of `.github/workflows/tests.yml`. It compares two kinds of pin with a count it takes from the owning script:

- `ALL <N> ... PASSED` in a workflow file, against the cases in the one `bin/test-*` script that the same step names.
- `hard=<N>` in `bin/test-run-meta-checks-local`, against the hard steps in the pre-push block of `bin/run-meta-checks-local`.

It counts from the `shfmt` syntax tree and never runs the scripts it reads. A mismatch prints the file, the line and the right number. The gate also fails when it cannot count. A counted case inside a loop, condition, pipeline or wrapper function is `UNRESOLVED`, and so is a runner step helper that the gate does not list. The same goes for a counter that is changed in `(( ))` or by `printf -v`, a counter set back to 0 after a case, and a runner step in another block, unless that block's condition names a different stage. A pin kind with no matches fails too, so a renamed summary line cannot turn the gate off unseen.

The runtime checks stay in place.

## Alternatives Considered

- Scan workflow files only, as the issue proposed. Rejected because the PR #4482 pin is not in a workflow, so that scan cannot see it.
- Count `run_case` lines with a regex. Rejected because it miscounts a call in a comment, a heredoc or a loop, and it needs a hand-kept line range for the database block.
- Run the script and read its total. Rejected because the `--db` self-test needs a live MariaDB, and `static-guards` has none.
- Replace each pinned number with a `[0-9]+` pattern. Rejected because a dropped case would then pass unnoticed.
- Extend one of the `bin/check-workflow-*` guards. Rejected because they check trigger and wiring rules, and none parses shell or owns count pins.
- Read the fixture-skipped steps from the `SKIP` lines in the golden text. Rejected because `reviewer-eval-validate` prints no `SKIP` line there. The gate names the three steps in a set instead.

## Consequences

- Positive: both past cases are failing fixtures in `bin/test-check-pinned-test-count`.
- Positive: a stale pin fails with the number to write, without a database or a self-test run.
- Negative: a correct PR that puts a counted case in a loop, or adds a step helper, turns `static-guards` red until the case is straight-line code or the gate learns the helper.
- Negative: the lists of step helpers and fixture-skipped steps are kept by hand inside the gate.
- Negative: the gate does not model an early return or exit between cases, a case function called through a variable or `eval`, or a counter defined in a sourced file. Only the runtime checks cover those.
- Negative: count pins of any other shape are not checked.

## References

- `bin/check-pinned-test-count`
- `bin/test-check-pinned-test-count`
- `bin/install-shfmt`
- `bin/run-meta-checks-local`
- `bin/test-run-meta-checks-local`
- `.github/workflows/migration-safety.yml`
- `.github/workflows/tests.yml`
- `.github/workflows/harness-legs.txt`
