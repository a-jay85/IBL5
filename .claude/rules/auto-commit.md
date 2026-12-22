---
description: Commit worktree work when done; amend vs new commit; PR-title type test; how a PR merges (armed only when the slim review seat is clean, required checks decide, UI diffs wait for human-approved).
last_verified: 2026-12-22
---

# Auto-Commit

**PR/commit title type.** Decision test: *"Would a league GM notice a new ability they didn't have before?"* Yes → `feat:`; invisible to a GM (dev tooling, refactor, doc, dep bump) → `chore:`/`fix:`/`refactor:`/`docs:`. Classify by what the diff **is**. Full rubric: `.claude/rules/commit-conventions.md`. The title type does not affect merging. The human-signoff hold keys on the diff (`bin/lib/ui-change-classifier.sh`).

`/post-plan` (auto-fired) commits worktree work and opens its PR. Outside it, when done, run `/commit-commands:commit`. Open an IBL5 PR only through `bin/post-plan-now` (`.claude/rules/workflow-continuity.md` § Post-Plan). `bin/lib/hand-pr-create-guard.py` denies a hand-run PR create on a-jay85/IBL5 and prints the route. When a hand PR is the right call, such as a branch stacked on a non-master base, prefix the create with `IBL5_HAND_PR_OK="<reason>"` (15+ characters). Skip when mid-task or only exploring.

If the auto-commit Stop hook nudges you mid-task, answer in one line and stop.

## Closing a backlog issue

When a PR fully fixes a backlog issue, its body needs `Closes a-jay85/IBL5-backlog#N`, one keyword per issue. Post-plan writes it only from a plan's `closes` bullets. With no plan, add it with `gh pr edit` once the PR is open, and check it. Syntax and check: `.claude/skills/backlog/SKILL.md` § Close on merge.

## Amend vs new commit

**Amend** (`--amend`) when ALL hold: the last commit in this conversation is what you're fixing; the user asked for a correction/tweak; it's NOT pushed yet.

**New commit** when ANY hold: distinct logical change; previous commit already pushed; you're unsure (default to new).

## Prose

Docs and PR bodies pass `bin/check-prose` (`.claude/rules/prose-style.md`). Chat replies follow the same style with no automatic check. In chat, write every PR or backlog item as a clickable link.

## Merging

Post-plan arms auto-merge only when the slim review seat ran on the head and does not hold the PR (ADR-0328). It also waits for /pr-review's done marker on the current tree or the same PR diff, and it holds on an important finding that no diff line carries (ADR-0332). Until that marker exists, the required `All checks settled` status stays pending with a `REVIEW-WAIT:` description (ADR-0332 addendum 2026-12-10). The post-plan sticky's slim hold also keeps the required status pending with a `REVIEW-HOLD:` description (ADR-0328 addendum 2026-12-15). Arming by hand no longer merges such a PR. Only `gh pr merge --admin` overrules it, and `--admin` skips every other required check too. The other hold conditions on the sticky are advisory and do not stop the arm. An important finding or a degraded seat leaves the PR unarmed and held for the owner. A hold also turns off auto-merge on a PR that was armed. Once armed, the required CI checks, plus the `human-approved` label on a UI diff, decide the merge. List the required checks with `gh api repos/a-jay85/IBL5/branches/master/protection --jq '.required_status_checks.contexts'`.

When the owner approves a non-UI PR, run `gh pr merge <N> --squash --auto`. For a UI PR, add the `human-approved` label as well.
