---
description: Read-on-demand companion to work-triage-detail.md with NO auto-attach trigger (its only paths entry is out-of-repo and never matches). Covers plan-gate-edit.sh Check 3, the gate that blocks editing a file in another worktree of this repo, plus which actions load a worktree's rules and how bash-guard.sh handles a `cd` into one.
last_verified: 2026-12-16
paths:
  - "~/.claude/hooks/plan-gate-edit.sh"
---

# Work Triage: Cross-Worktree Edit Gate

Read-on-demand companion to `work-triage-detail.md` § Other checks in the same hook. It never auto-attaches. Read it when that section sends you here.

Looking at files in another worktree is free. Changing them needs that worktree's rules.

`plan-gate-edit.sh` is one file registered on `Read|Edit|Write|Grep`, but only Check 1 implements the sweep trigger. Read the deny message before you assume you hit the 5-file limit. Check 3 denies an **Edit** or **Write** whose target sits in a *different* worktree of this same repo than the session cwd. It never denies a Read. A worktree the session has already stood in stays editable.

## Which actions load a worktree's rules

Measured on Claude Code 2.1.348 on 2026-12-16 (ADR-0046 addendum). Test again after a major upgrade.

| Action | Rules that load |
|--------|-----------------|
| Read, Edit, `cat`, or `cd` into another worktree | None from that worktree |
| A sub-agent that works in another worktree | Only the rules of the worktree the parent session is in |
| `EnterWorktree`, then touching files | The new worktree's rules. The old worktree's copies stay in context |
| A fresh session started in that worktree | Only that worktree's rules |

An edit in another worktree therefore runs without that branch's rules, and the gate exists to stop that. `EnterWorktree` fixes the missing rules but leaves two copies in context.

## What to do on a deny

1. **A few edits there.** Spawn `Agent(subagent_type: "sonnet-5-5")` and omit `model`. Sub-agents are exempt from the gate. Tell the agent to read the matching files in that worktree's `.claude/rules/` before it edits, because they do not load by themselves.
2. **The rest of the session belongs there.** From the main checkout, use `EnterWorktree`. From inside a worktree, hand off to a fresh session rooted in the target and leave the tree dirty. `ExitWorktree` does nothing for a session *launched* in a worktree, and a direct worktree-to-worktree `EnterWorktree` is rejected. Never relocate into the main checkout: it is read-only reference (ADR-0062).
3. **The override.** Read the matching rules there, say why you are overriding, then `touch /tmp/claude-tree-override-<session_id>` (example). It lasts for the session, where Check 1's override lasts for one turn.

## `cd` into another worktree

Check 15 in `~/.claude/hooks/bash-guard.sh` covers the Bash side. When every step of the command only looks at files, the hook puts the command in brackets, so it runs there and the session's folder stays put. This happens only in bypass permissions mode, because the rewrite has to approve the command. A command that may change files is denied, and so is a bare `cd`. A command you bracket yourself, such as `(cd <worktree> && bin/post-plan-now --auto)`, always passes this check.

Self-tests: `bash ~/.claude/hooks/test-plan-gate-edit.sh` and `bash ~/.claude/hooks/test-bash-guard-cd.sh`.
