---
description: "Automouse skip fixer: a Claude session fixes class-b skipped plans and ships each fix as a PR that merges on green CI."
last_verified: 2026-12-26
---

# ADR-0299: Automouse skip fixer

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** owner

This decision supersedes the design in PR #4463, which never merged.

## Context

A class b skip stops an automouse plan until the owner edits it. Class b is a plan defect, such as a Verification Matrix row with no realised check or a planned test file that was never written. About 2 to 3 such skips happen each week: 8 of the 27 skip reports since 2026-11-15.

A fixer that edits a plan or its tests can also weaken a check until it passes.

## Decision

`bin/automouse/run` starts a detached skip fixer for each plan a run skipped. `bin/automouse/skip-classify` sorts each skip report into class a (owner decides), b (the fixer may try) or c (environment, report only). Class a is the default, so an unknown shape never reaches a model.

For a qualifying skip, `bin/automouse/skip-fixer` runs one headless Opus session on a work copy of the plan. The wrapper then does the rest itself:

1. It commits the session's test edits.
2. It runs the gates from the main checkout: `bin/lib/plan-matrix-assertions`, plan conformance and `bin/check-plan`.
3. It installs the copy with one rename.
4. It ships with `bin/post-plan-now --auto --plan <plan>`.

The live plan stays untouched until the install, so a killed run leaves no fixer edits beside it. A fixer PR merges on green CI under [ADR-0323](0323-ci-decides-merges.md), like every other PR. A UI diff still waits for the `human-approved` label.

Each exit before the ship call takes the fixer commit off the branch and puts the original plan back. When `bin/post-plan-now` refuses or pauses after the ship call, the commit and the installed plan both stay.

The session must leave the main checkout alone. The wrapper compares the main checkout's tracked and untracked content, its HEAD, its git hooks and its local git config before and after the session, and fails the fix on a change.

The owner also decides these cases and gets a post in #errors: rebase conflicts, a fix that needs a `(one-time-check:)` tag, and a plan that needs the Opus judge.

Run controls:

- A lock under `skip-fixer/` allows one session at a time.
- The launch passes the skipped link's mtime, so a newer skip or a requeue stops the fixer.
- `bin/automouse/run` gives a slug at most two fixer attempts.
- The next automouse run posts once for a fixer that died with no outcome after two hours.
- The wrapper starts no session when `usage_zone` says drain or stop, and posts once with the rerun command.
- A `bin/post-plan-now` exit 75 posts nothing, because the coordinator replays that run after the reset.
- `AUTOMOUSE_SKIP_FIXER=0` is the off switch.

## Alternatives Considered

- **Auto-ship behind a plan-diff gate.** PR #4463 shipped fixes unattended when a script comparing the plan before and after the session found no loosened assertion. Rejected because: 14 of the 27 unresolved review threads on that PR were ways a session could fake a test and still pass the script. A string-level check cannot prove a rewritten assertion is as strong as the original. Fixer PRs still merge without the owner under ADR-0323. The wrapper's own gates and CI decide the merge, and no plan-diff script does.
- **Let the session classify the skip.** Rejected because: fixtures cannot test a model's choice, and a model errs toward trying.
- **Tell the session to run the gates.** Rejected because: a session can skip a step. The wrapper runs them.
- **Hook each `note_skip` call.** Rejected because: it misses disposals made by the post-plan prompt, and it races the runner's worktree cleanup.

## Consequences

- Positive: a skipped plan with a fixable test gap reaches a PR without the owner editing the plan.
- Negative: about 2 to 3 more PRs a week merge on CI alone, so a weak fix is caught only by the gates and CI.

## References

- `bin/automouse/skip-classify`
- `bin/automouse/skip-fixer`
- `bin/automouse/prompt-skip-fixer`
- `bin/test-automouse-skip-fixer`
- `.claude/rules/automouse-workflow-detail.md`

## Addendum 2026-12-20: case-count gate (backlog#2390)

The skip fixer now runs `python3 -m harness.case_count` from `$MAIN` after its commit and before the matrix gate. The gate runs each touched PHP file, Python file and Go package twice, on the base commit and on the fix, and compares the results one test case at a time.

It refuses a fix when any of these happens:

- A base case is missing from the fix.
- A case passed on base and does not pass on the fix.
- A PHP case makes fewer assertions than it did on base.
- A new case does not pass, or a new PHP case makes no assertions.
- The fix run exits nonzero, writes no readable result file or times out.
- A file runs 0 cases on both sides.
- A Python file defines a test name twice in one scope. Python keeps only the last one, so the other never runs while its case still passes.
- A case failed on base and passes on the fix. Added tests cannot repair a test, so the pass comes from a changed global or a flake.
- An existing PHP test file gains anything except public `test` methods and unused-name imports, or a Go test file in an existing package gains anything except imports and `TestXxx` functions. `harness/added_tests.py` compares tokens with comments dropped, so an existing line hidden in an added comment, string or block counts as lost.
- An existing Python test body loses a statement. Added quotes or an added block around old lines count as a loss.

The gate runs test code the session wrote, so the wrapper repeats its git-admin, MAIN and worktree integrity checks after the gate. It runs the gate with `PYTHONDONTWRITEBYTECODE=1`, because a new `.pyc` under MAIN's `harness/` would trip the MAIN ignored-file check.

Results from the real runners on 2026-12-20:

- Base against base, with a comment added to 66 PHP files, 58 Python files and 3 Go packages: 12 refusals, all `0 cases ran` on `ibl5/tests/DatabaseIntegration` files. The gate refused nothing else and left no new ignored file.
- Planted bad edits: it refused all six. A PHP `eval('exit(0);');` shows as an unreadable result file, because PHPUnit leaves a partial file behind.
- Replays of past fixer runs: 0 run, 1 skipped. The one saved `fix.diff` holds only a plan edit.

A fixer run that touches a DatabaseIntegration file is refused until the owner ships it by hand.

The open gap is an early `return` inside a Python or Go test body, tracked in [backlog#2554](https://github.com/a-jay85/IBL5-backlog/issues/2554).

References for this addendum:

- `tools/postplan-harness/harness/case_count.py`
- `tools/postplan-harness/tests/test_case_count.py`

## Addendum 2026-12-20: claimed branch, excluded groups, and work landed in jsb-native (backlog#2391)

The fixer finds the plan's worktree through the `branch.<name>.automousePlan` record that `bin/automouse/branch-slug` writes. Before this change it looked for a branch with the plan's own name, so a plan whose branch had another name stopped with `no worktree`. It still uses the plan's name when no branch carries a record, and it never uses a branch that another plan claimed.

The fixer also refuses a fix that adds a PHPUnit group listed under `<exclude>` in `ibl5/phpunit.xml`. PHPUnit never runs such a test. The case-count gate does not see the gap when other tests in the same file run. A group name that is not a plain string is refused too.

A plan whose whole change is in jsb-native leaves its IBL5 branch empty. When `bin/wt-remove` cannot delete the empty worktree, the plan lands in `skipped/` although its work is finished. The fixer used to ask the owner to fix such a plan by hand. It now moves the plan to `done/` and posts nothing, but only when all three checks pass:

- the report quotes the `wt-remove: kept` line for a failed delete,
- the branch that line names has no worktree and no commit of its own,
- each commit on the report's `jsb-native main` lines is on that branch and at most one day older than the report.

A check that cannot run sends the plan to the owner, as before.

## Addendum 2026-12-26: existing Python test code is frozen (backlog#2731)

The case-count gate now refuses any change to Python code that exists on base. Comments and formatting may still change. The old rule let a test body grow, so an added `continue`, `break` or `rows.clear()` could skip the old assertions while the case count stayed equal. PHP and Go tests already had the stricter rule. This also closes the Python half of the early `return` gap that the 2026-12-20 case-count addendum names. [PR #4920](https://github.com/a-jay85/IBL5/pull/4920) had already made the wrapper refuse an added `return` line.

The planning run tried about 40 kinds of added code against the old gate. It accepted several that change an old test from outside its body, so the gate now also refuses these:

- a new test above old code, because pytest runs a file top down and the new test can empty a shared list,
- anything added to an existing class, because it can replace a test or a constant that a class inherits,
- an old statement wrapped in triple quotes or moved,
- a mark argument that is not a literal, and an annotation that is not a plain type, because Python runs both at import,
- an import of a `test_` file, and a repeated import that undoes a later assignment,
- an import under a name that starts with `test` or `Test`, because pytest runs the imported function before the old tests,
- an import under a unittest hook name such as `setUpModule`, because pytest calls it before the old tests,
- an import from anywhere but the standard library, `pytest`, `harness` or `runner`, because a helper file can hold a fixture that replaces the one an old test asks for,
- an annotation that indexes an old class or a value imported from outside the standard library, because the lookup can change it.

A file that defines one name twice used to be refused even when nobody changed it. The gate now accepts it, because all of its old code must still be there in its old order.

One gap stays open. The gate runs each Python file alone, so it cannot see a new test that changes shared state in another file's run. A new test that uses a parametrized fixture with module or session scope can also run before an old one, because pytest regroups those tests.
