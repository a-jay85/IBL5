---
description: bin/owner-approve arming mechanics and the commit-nudge Stop hook. Lazy companion to auto-commit.md.
last_verified: 2026-12-02
paths:
  - "bin/owner-approve"
  - "bin/test-owner-approve"
no-adr: lazy companion holding text moved from auto-commit.md; no new decision surface
---

# Auto-commit detail

## Owner-approve mechanics

`bin/owner-approve N "<words>" [--option=<picked>]` reads the PR once, then fetches the base and the PR head from origin by explicit refspec, the way the CI `human-approved-fingerprint` job does. It computes the PR's own-diff fingerprint, posts the approval comment with that fingerprint in its marker, adds `human-approved` and runs `gh pr merge --squash --auto --match-head-commit <head>`. It reads no post-plan verdict and starts no post-plan run. It must run from a checkout of the repo, because the fingerprint needs git. A PR that already carries `human-approved` with auto-merge on gets nothing posted and exits 0.

Any gh or git failure refuses with exit 4. A refusal sends one DM, posts no PR comment and removes a label the run added. A rerun posts a second approval comment and arms. A GitHub rate limit waits for the reset, at most 240 seconds per run. The kept-unplanned bullets in the PR body are copied into the approval comment. `resolve-pr-refs.py` reminds a typed prompt to run the script. A card pick or AskUserQuestion answer gets no reminder; the run command in `.claude/rules/auto-commit.md` § Owner approval comment covers that case. Usage and exit codes: script header.

### Post-plan on an approved PR

An approval freezes the PR. Post-plan never pushes to a branch whose PR carries `human-approved`:

- In the harness, `LiveGit.push` reads the label before each push. On an approved PR it raises `ApprovalFrozen`, and a label read that fails blocks the push.
- `bin/postplan-fix` reads the label before its push and rejects the push on an approved PR or an unreadable label.
- Phase 2 skips its rebase on an approved PR, so a fix commit descends from the approved head.

A fix found after the approval goes to the stacked branch `<branch>-after-approval`. The harness pushes it with no force, opens or reuses a PR based on the approved branch, and sends one DM naming both PRs. The approved PR merges as approved. When it merges, GitHub retargets the stacked PR to master. When the fix commit does not descend from the approved head, or the stacked push or PR fails, the harness files one backlog issue and sends one DM.

CI's `human-approved-fingerprint` job is the only thing that drops an approval. It keeps the label while the PR's own-diff fingerprint equals the approved one, so a rebase or a master merge keeps it. New code in the own diff drops the label and turns auto-merge off.

## Commit-nudge Stop hook

`~/.claude/hooks/auto-commit-reminder.sh` nudges at turn-end on a dirty tree, once per HEAD, and stays silent under `CLAUDE_HEADLESS`. It cannot tell if the work is done.
