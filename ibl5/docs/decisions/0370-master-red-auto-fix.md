---
description: The errors-watch tick starts one capped headless session when master is confirmed red, and a script judges its diff before the shell adds the hotfix label.
last_verified: 2026-12-25
---

# ADR-0370: Start one automatic fix session when master is confirmed red

**Status:** Accepted
**Date:** 2026-12-22

## Context

On 2026-12-22 `Tests and Analysis` went red on master at 22:38Z and stayed red until 02:01Z. The first fix PR opened at 00:15Z. Every other PR waited for that time, because a red master blocks merges. The watcher from [ADR-0337](0337-errors-auto-handler.md) starts a session only after a Discord post arrives, and its session has no way to label a fix PR for the hotfix lane from [ADR-0223](0223-hotfix-merge-lane.md).

## Decision

- **Trigger.** Each `bin/errors-watch` tick reads the live GitHub state before it reads Discord. A Discord outage cannot delay a fix.
- **What red means.** `bin/master-red-watch --state` owns the definition: the newest run of a gating workflow failed on attempt 2 or later. The first failure still gets its automatic rerun.
- **Cap.** One red period gets at most 2 sessions, one at a time. A new red commit joins the running session through a file the runner updates. After the second try the owner gets a message and nothing more starts. When a fix PR merges, a red run that started before the merge does not start the second try. The owner gets one message if no newer run has settled it after 90 minutes.
- **Label.** The session never labels its PR. `bin/lib/master_red_fix.py` compares the PR with master and refuses a deleted test, a skip marker, a lost assertion and any change to a check, workflow or baseline. A `bin/lib/` file counts as part of a check when a check or a workflow names it, or when another library of a check does. An exact revert of a commit from the red range is exempt. The shell adds `hotfix` only after that check passes, and it checks every new head again. When master turns green first, the same check runs before the period closes, and the period stays open while post-plan is still shipping.
- **Test structure.** For a changed test file, `bin/lib/master_red_shape.py` compares what surrounds each assertion before and after. It refuses a new enclosing block or condition, a new exit above an assertion, a changed skip, group, requires or build marker, a change to the lines that set a shell harness's exit status, and a retry count, a second Python definition of the same name, and a line that can stop other test files. A file it cannot read is refused too. The check lists what may change, so a shape nobody thought of goes to the owner.
- **What a test checks.** `bin/lib/master_red_rows.py` refuses a change that swaps an assertion for another kind, makes one read fewer values, compares a value with itself, adds an operator that joins or compares values (`$ok || true`), or leaves fewer rows of test data in the file. The call count and arguments of a PHPUnit mock belong to its assertion. `bin/lib/master_red_shape.py` refuses a new expected exception in a PHP test that was there before, and a new `recover()` in Go. A call counts as an assertion when its name starts with `check` or `verify`, or when the test file defines the function and its body asserts. A helper that another file defines under a different name does not count. The expected value of an assertion may change, because a correct fix often changes it. A value swapped for an easier one is therefore left to the review seat.
- **What an assertion reads.** `bin/lib/master_red_inputs.py` refuses a change that sets a value to a constant right above the assertion that reads it. It also refuses a looser option on a check, such as a higher screenshot threshold, a new mask or a disabled accessibility rule, and a new entry in a list of exemptions. A constant that other code uses before the assertion is an input to the test and may change. A constant hidden in a closure or a new function is left to the review seat.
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
- Negative: a fix that renames a test, wraps an assertion or rebuilds a harness's ending goes to the owner, even when it is right.
- Negative: nothing starts while the Mac sleeps or is offline.
- Negative: a push after the label keeps it until the next tick reads the new head, at most about 3 minutes. A tick that cannot read the master runs takes the label off such a head, and the head gets it back once it passes the check.
