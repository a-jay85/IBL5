---
description: bin/lib/prefire-verify gains a static-guards stage that runs the guards of CI's Static guards job on the Mac before a PR opens, reading the list from tests.yml and running in a throwaway clone.
last_verified: 2026-12-25
---

# ADR-0369: Run CI's static guards in prefire-verify before a PR opens

**Status:** Accepted
**Date:** 2026-12-22
**Deciders:** ajaynicolas
Related: ADR-0241 (phpunit stage), ADR-0249 (pytest stage), ADR-0253 (shell stage)

## Context

From 2026-12-15 to 2026-12-22, 55 `Tests and Analysis` runs on pull requests failed. In about 16 of them, `Static guards` was the only red job. Each one costs a CI round, a fix commit and a new review. Most of these guards are greps and small parsers that need no database and no browser, and the session that wrote the code can fix a hit in one edit.

## Decision

`bin/lib/prefire-verify` gains a `static-guards` stage in `all`, after `shell`. It calls `bin/lib/static-guards-local.py`, which does the following.

- It reads the `static-guards` job from the `.github/workflows/tests.yml` of the tree under test. A step shape it does not know exits 3.
- It writes the working tree as one commit on the merge-base, clones the repository to a temp directory and runs the guards there, six at a time. The user's tree and index stay as they were.
- It leaves harness runs, tool installs, steps that read a GitHub value and steps with their own `if:` to CI, and names each step it skips whole, except a step that only runs harnesses.
- It reruns a red guard on the merge-base when the job there has the same step. The same exit code and the same findings there print `WARN` and do not count, so a failure the branch did not touch blocks nobody. Commit ids, temp paths, line numbers, times, size counts and lines about passing items may differ. A second violation on top of an old one changes the output, so it counts.
- It exits 5 and names the guard when there is no verdict: the guard timed out twice, it checked nothing on both commits (exit 2 or higher, a crash or a missing tool), or it is red and its base run timed out twice or could not run. A guard that runs on the merge-base and breaks on the branch is red.

At the fire point, when `gh pr list --head <branch> --state open` returns a PR, a red guard (exit 1) warns, unless another guard gave no verdict, and the stage passes with no pass record. The red-CI rescue re-fires a branch with an open PR through this gate, and a refusal would stop the round that fixes it. A pushed branch with no open PR, a detached HEAD or a failed `gh` call is refused, because a checkpoint push can happen before any PR or CI run exists.

## Alternatives Considered

- Add the guards to `bin/run-meta-checks-local`. Rejected because post-plan runs it with no fix round, so a red guard there leaves the PR unarmed. The prefire gate refuses while the building session can still fix the tree.
- Keep a hand-written list of guards. Rejected because it goes stale each time a guard joins `tests.yml`.
- Run the guards in the worktree itself. Rejected because guards that compare commits do not see uncommitted work, and gitignored files change some results.
- Run them in a git pre-commit hook. Rejected because it adds about a minute to every commit.

## Consequences

- Positive: a guard failure reaches the session that caused it, before a PR exists. A replay of four red pull request heads from CI reported the same red guard for each.
- Positive: a new guard in `tests.yml` runs on the Mac with no second edit.
- Negative: the first fire on a tree takes about a minute longer. The pass is cached by tree and merge-base.
- Negative: a new YAML shape in the job stops the stage with exit 3 until the parser learns it.
- Neutral: CI still runs every guard and stays the required check.

## References

- `bin/lib/static-guards-local.py`
- `bin/lib/prefire-verify` (`stage_static_guards`)
- `bin/test-prefire-verify` (`case_guards_*`)
- `.github/workflows/tests.yml`
- `ibl5/docs/decisions/0253-prefire-shell-harness-stage.md`
- `.claude/rules/workflow-continuity-prefire.md`
