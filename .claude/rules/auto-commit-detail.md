---
description: The commit-nudge Stop hook. Lazy companion to auto-commit.md.
last_verified: 2026-12-03
paths:
  - "bin/lib/git-helpers.sh"
no-adr: lazy companion holding text moved from auto-commit.md; no new decision surface
---

# Auto-commit detail

## Commit-nudge Stop hook

`~/.claude/hooks/auto-commit-reminder.sh` nudges at turn-end on a dirty tree, once per HEAD, and stays silent under `CLAUDE_HEADLESS`. It cannot tell if the work is done.
