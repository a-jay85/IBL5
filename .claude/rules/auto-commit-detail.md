---
description: bin/owner-approve arming mechanics and the commit-nudge Stop hook. Lazy companion to auto-commit.md.
last_verified: 2026-12-03
paths:
  - "bin/owner-approve"
  - "bin/test-owner-approve"
no-adr: lazy companion holding text moved from auto-commit.md; no new decision surface
---

# Auto-commit detail

## Owner-approve mechanics

`bin/owner-approve` on a plain approval posts the comment, turns off any older auto-merge, refreshes a stale `human-approved` record, adds the label and arms with `--match-head-commit`. It waits for no post-plan run and reads no verdict. The wait, the READY verdict and the kept-items re-review apply to `--finish` on a fix-first approval. A chain carry still needs a READY verdict. An approval covers a kept finding when one approved line cites every changed file the finding cites, at the approved diff, so a reworded re-review still matches. A finding that cites no changed file is not covered. Only a fix-first `--finish` also accepts the kept items the approval listed. A chain carry whose verdict is NOT READY refuses. `resolve-pr-refs.py` injects the flags only on a typed prompt. A card pick or AskUserQuestion answer gets no injection; the run command and the `--fix-first` and `--finish` flags in `.claude/rules/auto-commit.md` § Owner approval comment cover that case. Usage and exit codes: script header.

### Post-plan carry

Post-plan carries an owner approval across its own fix commits. After it posts its verdict comment, the harness runs `bin/owner-approve N --carry` when a dropped approval is what holds the PR. The script re-adds `human-approved` only when three rules hold:

- Every diff fingerprint step since the newest genuine approval is a link in the local approval ledger. The harness writes a link when it makes a fix commit, and the ledger sits under the git common dir, so no push can add one.
- The verdict on the head is READY or READY WITH NOTES.
- No linked file is under `LOCAL_GATE_PATH_PREFIXES` in `tools/postplan-harness/harness/fidelity.py`, which now lists `bin/owner-approve`.

A PR that touches a UI path never carries. The CI `human-approved-fingerprint` job still decides: it keeps the label only on a bot record equal to the current fingerprint. The carry never arms and never waits. Its last line is `RESULT: carried`, `RESULT: carry-unchanged` (exit 0) or `RESULT: not-carried` (exit 4, nothing posted), and bad flags exit 2. A carry comment never counts as an approval.

A fix-first `--finish` records the files the fix changed. A kept-unplanned line that cites only those files, gate files excluded, then counts as owner-requested scope. So `--finish` may re-fire post-plan once.

### Detached mode

A plain approval, with or without `--detach`, runs in the foreground and submits no job. Job `com.ibl5.owner-approve-N` exists only for `--finish --detach` and `--fix-first` follow-ups. A plain `--finish --detach` launches a job that arms at once. The log is `~/Library/Caches/com.ibl5.owner-approve/owner-approve-N.log`. The job DMs the owner on every exit except an armed one. A second `--detach` while the job is listed exits 7 and posts nothing. A `--fix-first` posted while the job waits makes the job refuse before it arms. A failed launch leaves the approval in place, and `bin/owner-approve N --finish --detach` resumes it. `bin/approve-click-tick` keeps the foreground form. A plain approval's rate-limit wait therefore runs in the foreground. The script avoids `nohup` because a `nohup` child dies with the Bash tool's process group. To cancel a waiting job, run `launchctl remove com.ibl5.owner-approve-N`. When GitHub rate-limits a call, the waiter sleeps until the reset and re-checks the PR before it arms. Its rate-limit waits share one deadline, set by `--timeout` (3600 seconds by default) and counted from the job's start. Time spent waiting on a live post-plan run uses it up, so a later rate limit may get a shorter wait or none. The job refuses to arm when a limit outlasts the time left. It also refuses when a re-check after a wait fails, such as on a moved head. Both refusals DM the owner. `RESULT: already-armed` comes from `--finish` only when all five hold: the PR is open, its head is the head that was read, it carries `human-approved`, auto-merge is on, and this login posted an `owner-approve-carry` comment naming that head.

### Changed diff after approval

Post-plan compares the PR's own-diff fingerprint before each push, after the Phase 2 merge, after a rebase-only run and at the end of the run. A covered change keeps the arm, held runs included. A carry-eligible change turns auto-merge off before the push and leaves `--carry` to decide. Anything else, an unreadable fingerprint included, turns auto-merge off and DMs the owner the changed lines once. `bin/postplan-fix --holdrepeat` skips a PR that is armed or labelled `human-approved`.

## Commit-nudge Stop hook

`~/.claude/hooks/auto-commit-reminder.sh` nudges at turn-end on a dirty tree, once per HEAD, and stays silent under `CLAUDE_HEADLESS`. It cannot tell if the work is done.
