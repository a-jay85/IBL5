---
description: A change to what a button, form or admin step does gets pressed on a local copy of real data, then pinned by an E2E test that presses it and checks what was saved.
paths:
  - "ibl5/modules/**/*.php"
  - "ibl5/scripts/**/*.php"
  - "ibl5/classes/**/*Controller.php"
  - "ibl5/classes/**/*Handler.php"
  - "ibl5/classes/**/*Processor.php"
  - "ibl5/classes/**/*Service.php"
  - "ibl5/classes/**/*Step.php"
  - "ibl5/classes/**/*View.php"
  - "ibl5/tests/e2e/**/*.ts"
last_verified: 2026-12-17
---

# Press the Button

This rule covers a change to what happens when someone presses a button, submits a form or runs an admin step. A change to looks or wording only is out of scope. So is a refactor that keeps the result the same.

Do these three steps before you ship.

1. **Press it on real data.** Run `bin/wt-stack start <slug>` with no data flag, so the stack loads a copy of production data. Press each changed control in a browser on `http://<slug>.localhost/ibl5/`. Read the database rows before and after. Never press a control on iblhoops.net to test it.
2. **Fix what breaks.** A bug in the control's own path belongs in this PR, even when an older PR caused it. File a backlog issue for anything else.
3. **Pin it with an E2E test.** The test presses the control, waits for the success message, and checks the saved rows or the page that shows them. It must fail when the save does not happen.

A test that only checks a refusal does not count. Keep the refusal tests and add the success press beside them.

## Shared test data is no reason to skip the success press

CI specs share one database, so the test sets up its own rows and removes them afterwards. Add a `test-state.php` action when no helper fits. Copy the `Generate Season Awards button: awards are recorded` test in `ibl5/tests/e2e/smoke/updater-awards.spec.ts`. It notes the highest row ids before the press, and `afterEach` deletes only newer rows.

PR #4642 shows the mistake. Its spec said a success would change the shared database, so it tested only refusals. The owner got the PR with no browser run of its main buttons.

PR #4827 shows the rule working. A check against real data found that two awards buttons rejected every click. The PR fixed them and added tests that press both.

## When no E2E test can press it

Write `**Button test:** none: <reason>` in the plan's `## Outcome` section, or in the PR body when there is no plan. The slim reviewer then holds the PR for the owner. A busy shared database is not a valid reason.
