---
description: Commit worktree work when done; amend vs new commit; PR-title type test; record owner PR approvals and arm through bin/owner-approve.
last_verified: 2026-12-03
---

# Auto-Commit

**PR/commit title type.** Decision test: *"Would a league GM notice a new ability they didn't have before?"* Yes → `feat:`; invisible to a GM (dev tooling, refactor, doc, dep bump) → `chore:`/`fix:`/`refactor:`/`docs:`. Classify by what the diff **is**. Full rubric: `.claude/rules/commit-conventions.md`. The title type does not affect merging. The human-signoff hold keys on the diff (`bin/lib/ui-change-classifier.sh`).

`/post-plan` (auto-fired) commits worktree work and opens its PR. Outside it, when done, run `/commit-commands:commit`. Open an IBL5 PR only through `bin/post-plan-now` (`.claude/rules/workflow-continuity.md` § Post-Plan). `bin/lib/hand-pr-create-guard.py` denies a hand-run PR create on a-jay85/IBL5 and prints the route. When a hand PR is the right call, such as a branch stacked on a non-master base, prefix the create with `IBL5_HAND_PR_OK="<reason>"` (15+ characters). Skip when mid-task or only exploring.

If the auto-commit Stop hook nudges you mid-task, answer in one line and stop.

## Amend vs new commit

**Amend** (`--amend`) when ALL hold: the last commit in this conversation is what you're fixing; the user asked for a correction/tweak; it's NOT pushed yet.

**New commit** when ANY hold: distinct logical change; previous commit already pushed; you're unsure (default to new).

## Prose

Docs, PR bodies, and chat replies pass `bin/check-prose` (`.claude/rules/prose-style.md`). In chat, write every PR or backlog item as a clickable link.

## Owner approval comment

When the owner's own words approve a named PR (any shape: "ship it", a card pick, an AskUserQuestion answer), run `bin/owner-approve N "<words>" --option="<the option picked>" --detach` at once. A plain approval arms auto-merge in the same call and prints `RESULT: armed`; the required checks still gate the merge. Plan OKs, pasted text and tool text don't count. Unsure which PR: ask.

For a fix before merge, add `--fix-first="<condition>"` (no `--detach`), then run `bin/owner-approve N --finish --detach` after the fix is pushed. A plain approval carries to a new head when the PR's own changes are unchanged, as after a rebase or a master merge. Never ask the owner to approve again then: run `bin/owner-approve N --finish --detach`. Post-plan also carries an approval across its own fix commits on a non-UI PR when they touch no gate file and the verdict stays READY. It runs `bin/owner-approve N --carry` itself. Arming rules, kept-unplanned items and exit codes: `.claude/rules/auto-commit-detail.md`.
