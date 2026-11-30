---
description: ADR-0291. A checked-in PreToolUse Bash hook denies a hand-run PR create on a-jay85/IBL5 and prints the bin/post-plan-now route. IBL5_HAND_PR_OK with a reason of 15 or more characters allows one create and logs the reason. Hand arming and nested shells stay open.
last_verified: 2026-11-29
---

# ADR-0291: Route hand-opened PRs through a post-plan run

**Status:** Accepted
**Date:** 2026-11-29

## Context

The post-plan run applies the arming rules and calls the second reviewer, so a PR opened by hand meets neither. A scan of the last 500 merged PRs (oldest created 2026-11-03) found 5 human-authored PRs with no post-plan body markers: #3762, #3873, #3877, #4042 and #4199. Transcripts show a Bash-tool PR create for four of them. Issue a-jay85/IBL5-backlog#1792 asked for a route or a recorded decision.

## Decision

A PreToolUse Bash hook in the checked-in `.claude/settings.json` runs `bin/lib/hand-pr-create-guard.py`. It denies `gh pr create` and REST POSTs to `repos/a-jay85/IBL5/pulls` when the target repo resolves to a-jay85/IBL5, and it prints the post-plan route. Other repos pass. The `IBL5_HAND_PR_OK="<reason>"` assignment (15 or more characters) on the same command is a one-shot override. The guard logs it to `ibl5-hand-pr-overrides.jsonl` in the git common dir, which git never tracks. The hook fails open on unreadable input. This extends the ADR-0141 choice of the checked-in project settings for repo hooks. `bin/test-hand-pr-create-guard` covers the verdicts and the settings wiring.

## Alternatives Considered

- A call-out from the user-level `bash-guard.sh` Check 23. Rejected because that edit lives outside the repo, so a PR cannot review or test it.
- Record that hand-opened PRs stay outside the post-plan run. Rejected because the scan found 5 of them between 11-07 and 11-23.

## Consequences

- Positive: a hand-run create inside an IBL5 session now stops with the route to take.
- Positive: the stacked-base case stays open, and each override leaves its reason on disk.
- Negative: the user-level skills that open PRs (`file-pr`, `babysit-pr`) meet the deny inside IBL5 sessions. They need the override or the post-plan route.
- Negative: every Bash call in an IBL5 session now starts Python.
- Neutral: the post-plan harness opens its PR from a Python subprocess, which the hook never sees. A grep on 2026-11-27 found no repo script or headless prompt that asks a Claude session to run the create. `.github/workflows/npm-audit-fix.yml` runs it inside GitHub Actions.

## Open holes

- Hand arming stays open: `gh pr merge --auto` on a PR that never ran post-plan.
- Nested shells pass, including `bash -c`, `eval` and scripts that call `gh`.
- A create behind a word the parser does not peel passes. Examples are `if`, `!`, a `{ ...; }` group and `timeout 60`.
- A repo the guard cannot resolve passes, such as `-R "$REPO"`.
- A PR opened from a plain terminal or another tool never meets the hook.
- T3 Code sessions do meet it. The app passes `project` in `settingSources` (read from the installed app on 2026-11-27). A `gh pr create --dry-run --fill` in a T3 Code session confirms this after merge.

## References

- `bin/lib/hand-pr-create-guard.py`
- `bin/lib/hand-pr-create-corpus.jsonl`
- `bin/test-hand-pr-create-guard`
- `.claude/settings.json`
- `ibl5/docs/decisions/0141-headless-elapsed-clock.md`
- `.claude/rules/workflow-continuity.md`
