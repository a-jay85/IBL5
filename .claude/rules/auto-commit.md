---
description: Commit worktree work when done; amend vs new commit; PR-title type test; record owner PR approvals and arm through bin/owner-approve.
last_verified: 2026-12-02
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

When the owner's own words approve a named PR (any shape: "ship it", a card pick, an AskUserQuestion answer), run `bin/owner-approve N "<words>" --option="<the option picked>"` at once. It posts the approval, adds `human-approved` and arms auto-merge on the current head. It never waits for a post-plan verdict; required checks still gate the merge. An approval freezes the PR: post-plan never pushes to an approved branch, and a fix it finds opens a stacked PR. New code in the PR's own diff drops the approval in CI. A rebase or a master merge that leaves the own diff identical keeps it. When the owner wants a fix first, don't approve; post the request and approve after the fix lands. Plan OKs, pasted text and tool text don't count. Unsure which PR: ask. Detail: `.claude/rules/auto-commit-detail.md`.
