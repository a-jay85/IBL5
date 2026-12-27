---
description: Shell code under bin/ names its repo on each git worktree call and get_worktree_path call; bin/check-git-repo-root-arg enforces it outside the test scripts.
last_verified: 2026-12-27
---

# ADR-0379: Git worktree calls name their repo

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** Repo owner (backlog#2403)

## Context

PR #4723 ran `bin/wt-remove` by absolute path from the worktrees parent directory, which is outside any repo. It exited 128. `bin/wt-down` hid the same failure behind `|| true` and skipped the Docker teardown. PR #4738 fixed those two scripts, and nothing stopped the next script from doing the same.

## Decision

Shell code under `bin/` names its repo on each `git worktree` call and each `get_worktree_path` call. A script that means the caller's cwd says so by ending the statement with `# git-cwd-ok: <reason>`, and an empty reason is a hit. `bin/check-git-repo-root-arg` enforces this on the tracked shell scripts under `bin/`, except test harnesses and fixtures, in the `static-guards` job of `.github/workflows/tests.yml`. Its harness `bin/test-check-git-repo-root-arg` runs in the same job.

## Alternatives Considered

- **A flag on `bin/check-git-name-only-quoting`.** The two gates share a parser and nothing else. Rejected because a merged script would need a rule selector on every option.
- **A plain grep.** Rejected because it flags the help heredoc in `bin/wt-new`, the prompt string in `bin/burndown-loop` and several error messages.
- **A baseline file of allowed sites.** Rejected because only three statements need an exception, and a reason beside the code stays true when lines move.

## Consequences

- Positive: a new cwd-dependent worktree lookup fails CI with the file and line.
- Positive: each deliberate cwd read carries its reason in the code.
- Negative: the gate does not read Python argv lists.
- Negative: the gate does not read `bash -c '...'`, `trap '...'` or `eval '...'` strings.
- Negative: the gate does not read a script that a heredoc writes out, such as the `RUNNER_EOF` blocks in `bin/plan-now`. That text looks the same as prose. A `$(...)` in an unquoted heredoc runs at once, so the gate does read it.
- Negative: the gate misses a call in a long statement that the scanner misreads as balanced.
- Negative: the gate knows a fixed list of wrappers, such as `_gc_do`, `env`, `eval`, `timeout` and `xargs` (`WRAPPER_VALUE_OPTS` in `bin/lib/git-repo-root-arg.py`). It misses a call behind any other wrapper function.
- Negative: the gate reads `"$GIT"`, `"$BD_GIT"`, `"${GIT:-git}"` and `/usr/bin/git` as git. It misses git held in an array or in a variable with another name.
- Negative: the gate misses `git "$OPTS" worktree`.
- Negative: any `-C` value counts as naming the repo, even `.`.
- Negative: other git subcommands stay unchecked.

## References

- `bin/check-git-repo-root-arg`
- `bin/lib/git-repo-root-arg.py`
- `bin/test-check-git-repo-root-arg`
- `bin/lib/git-name-only-quoting.py`
- `bin/lib/wt-guards.sh`
- `.github/workflows/tests.yml`
