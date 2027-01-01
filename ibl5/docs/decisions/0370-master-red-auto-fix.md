---
description: The errors-watch tick starts one capped headless session when master is confirmed red, and a script judges its diff before the shell adds the hotfix label.
last_verified: 2026-12-29
---

# ADR-0370: Start one automatic fix session when master is confirmed red

**Status:** Accepted
**Date:** 2026-12-22

## Context

On 2026-12-22 `Tests and Analysis` went red on master at 22:38Z and stayed red until 02:01Z. The first fix PR opened at 00:15Z. Every other PR waited for that time, because a red master blocks merges. The watcher from [ADR-0337](0337-errors-auto-handler.md) starts a session only after a Discord post arrives, and its session has no way to label a fix PR for the hotfix lane from [ADR-0223](0223-hotfix-merge-lane.md).

## Decision

- **Trigger.** Each `bin/errors-watch` tick reads the live GitHub state before it reads Discord. A Discord outage cannot delay a fix.
- **What red means.** `bin/master-red-watch --state` owns the definition: the newest run of a gating workflow failed on attempt 2 or later. The first failure still gets its automatic rerun.
- **Cap.** One red period gets at most 2 sessions, one at a time. A new red commit joins the running session through a file the runner updates. After the second try the owner gets a message and nothing more starts. When a fix PR merges, a red run that started before the merge does not start the second try. The owner gets one message if no newer run has settled it after 90 minutes. A fix PR that was closed without a merge ends the tries too. While the usage gate holds the post-plan run of a fix, no second try starts.
- **Label.** The session never labels its PR. `bin/lib/master_red_fix.py` compares the PR with master and refuses a deleted test, a skip marker, a lost assertion and any change to a check, workflow, baseline or package lockfile. A `bin/lib/` file counts as part of a check when a check or a workflow names it, or when another library of a check does. An exact revert of a commit from the red range is exempt. The shell adds `hotfix` only after that check passes, and it checks every new head again. When master turns green first, the same check runs before the period closes, and the period stays open while post-plan is still shipping or paused.
- **Test structure.** For a changed test file, `bin/lib/master_red_shape.py` compares what surrounds each assertion before and after. It refuses a new enclosing block or condition, a new exit above an assertion, a changed skip, group, requires or build marker, a change to the lines that set a shell harness's exit status, and a retry count, a second Python definition of the same name, and a line that can stop other test files. One process runs many test files, so a new one may hold its own tests and nothing that replaces a function, class or value for the others. A file it cannot read is refused too.
- **What a test checks.** An existing test file may change only its comments, its blank space and the literal that an exact comparison expects, such as the `1` in `assertSame(1, vote())` or `h_eq "exit" 1 "$rc"`. The new literal keeps its kind and is never empty. `bin/lib/master_red_literals.py` checks this last, and every other edit goes to the owner. That covers a weaker assertion, a dropped row of test data and a value set just before the check reads it. A file that tests load, such as a fixture, a mock or a `conftest.py`, goes to the owner too. A new test goes in a new file. The expected value may change because a correct fix often changes it. A value swapped for an easier one is therefore left to the review seat.
- **Shared test code.** A test library outside a test folder looks like production code, so `bin/lib/master_red_loads.py` asks what loads the changed file. A `bin/lib/` file, a Go file, a PHP class, a script module or a data file passes only when production code on master loads it, itself or through other libraries. Inside such a file, a changed function passes only when production code calls it. A file whose name says test, such as `bin/bug-pipeline-test-env`, goes to the owner. When the check finds no proof either way, the owner decides.
- **Swallowed failures.** `bin/lib/master_red_shape.py` refuses a new expected exception in a PHP test that was there before, and a new `recover()` in Go. A call counts as an assertion when its name starts with `check` or `verify`, or when the test file defines the function and its body asserts. A helper that another file defines under a different name does not count.
- **Refusal.** A refused PR loses the label and becomes a draft, so it cannot merge once master is green. The owner decides from there.
- **Untrusted text.** CI logs and commit messages reach the prompt between markers with a random nonce. No message to Discord carries log text.

The diff check is a floor under the review seat. It catches the cheap ways to turn a check green. The seat still judges whether the fix is right.

## Alternatives Considered

- **Start from the Discord post.** It adds up to 3 minutes and fails when Discord does. The post now only gets an emoji that follows the red period.
- **Let the session add the label.** The model that wrote the fix would then decide that it may skip the red-master hold.
- **Run the session in GitHub Actions.** It needs a Claude credential in CI and cannot use the local worktree and post-plan tools.

## Consequences

- Positive: a session starts within one tick of the second failure. A replay of 2026-12-22 starts it at 23:12:00Z, 63 minutes before the first fix PR of that night.
- Positive: the generic handler no longer starts a second session for the same red master.
- Negative: a gate or workflow bug that makes master red cannot be fixed this way. The check refuses the PR and the owner gets it.
- Negative: a fix that changes the setup of an existing test, or adds a test to an existing file, goes to the owner.
- Negative: a fix that renames a test, wraps an assertion or rebuilds a harness's ending goes to the owner, even when it is right.
- Negative: a fix to code that production does not use yet, such as a class that only its own test names, goes to the owner.
- Negative: the loader check reads names. A file that code loads through a name built at run time goes to the owner. A command in `bin/` counts as started by hand, so an edit to one that only tests run is left to the review seat.
- Negative: nothing starts while the Mac sleeps or is offline.
- Negative: a push after the label keeps it until the next tick reads the new head, at most about 3 minutes. A tick that cannot read the master runs takes the label off such a head, and the head gets it back once it passes the check.

## Addendum 2026-12-29: a passed recheck also ends the red

For `E2E Tests`, a recheck run that passes on a later commit ends the red ([ADR-0149](0149-required-ci-aggregator-all-checks-green.md)). `bin/master-red-watch --state` then reports the workflow green and names the recheck as its green run, so the red period closes and the next red gets its own two tries. When the recheck runs cannot be read, it reports the workflow `unsettled`, so one failed read never reopens a closed period.
