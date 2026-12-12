---
description: PR body ## Manual Testing must match the plan's Verification Matrix, and how the clearance rule and tick audit read it — lazy-loaded on rule doc edits; governs PR authorship.
last_verified: 2026-12-12
paths: ".claude/rules/*.md"
---

# PR Body Test Claim

## Rule

The `## Manual Testing` section of every PR body must accurately reflect what the plan's
Verification Matrix says actually ran.

**When the Verification Matrix has executable rows** (PHPUnit, API-test, E2E, CLI-executable):
describe what was exercised and what the outcome was. Do NOT invent steps that were not run.

**When the Verification Matrix has zero executable rows** (docs-only, config-only, or
purely static changes): write exactly this instead of a testing narrative:

> No manual testing needed — verification is static; the plan's Verification Matrix has no executable rows.

Do NOT write "I clicked through the UI", "I checked the page loaded", or any other
first-person testing claim for a change that has no corresponding Matrix row. A fabricated
claim in the PR body obscures the real coverage level from reviewers and from the post-plan
audit trail.

## Clearance and the tick audit

`pr_manual_testing_clearance` in `bin/lib/pr-armable.sh` and `manual_testing_verdict` in `tools/postplan-harness/harness/armable.py` return the same verdict, and both read every `## Manual Testing` window in the body. Any unchecked `- [ ]` box in the section holds the PR, even beside the sentinel. Otherwise the section clears when it carries the sentinel or at least one ticked `- [x] **<id>**` row outside a code fence. Bare `- [x]` bullets do not count. A section with neither stays held, and `bin/pr-triage --held` names which cause applies.

The clearance reads only the body. A bot tick counts the same as an owner tick. To see when each row was ticked, read the PR body's edit history:

```bash
gh api graphql -F owner=a-jay85 -F repo=IBL5 -F pr=<number> -f query='
query($owner:String!,$repo:String!,$pr:Int!){repository(owner:$owner,name:$repo){
pullRequest(number:$pr){userContentEdits(first:100){nodes{editedAt editor{login} diff}}}}}'
```

Each node's `diff` shows the body change and `editedAt` shows when. The `editor.login` field cannot tell a bot tick from an owner tick: the harness edits the body under the owner's account, so every edit shows `a-jay85`. To find the harness's ticks, match `editedAt` against the `phase6.7: rows=N ticked=N` line in that run's log, `/tmp/post-plan-now-<slug>-<timestamp>.log`. An edit with no matching run is an owner tick.

## What triggered this rule

ci-backlog finding 9.2 (resolved in PR #2044): a docs-only PR body described manual
testing steps that were never performed, giving reviewers false assurance about coverage
level. The Verification Matrix for that PR contained no executable rows.

## Application

| Plan Verification Matrix | PR body `## Manual Testing` |
|---|---|
| Has PHPUnit / API / E2E / CLI rows | Describe what ran and the outcome |
| Zero executable rows (all static) | "No manual testing needed — verification is static; the plan's Verification Matrix has no executable rows." |
| Mix of static + executable | Describe only the executable rows that ran |

## Calibration

This rule governs the **claim** in the PR body, not whether tests exist. If the plan
deliberately carries zero executable rows (e.g. a docs-only change where all verification
is `bin/check-docs` gate output), that is valid — just state it honestly.
