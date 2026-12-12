---
description: ADR-0343. A whole-tree CI gate, bin/check-untracked-files-no-before-delete, blocks a git status probe under bin/ that hides untracked files
last_verified: 2026-12-12
---

# ADR-0343: Gate cleanliness probes that hide untracked files

**Status:** Accepted
**Date:** 2026-12-12

## Context

A script that removes a worktree first asks `git status` whether the worktree is clean. New work in a worktree is untracked until someone commits it. A probe that hides untracked files calls that worktree clean, and the removal deletes the work.

PR #3455 added `bin/lib/wt-gc-reap.sh` with a `--untracked-files=no` probe before a worktree removal. Review caught it, and the squash merge landed `--untracked-files=all`. The bad line never reached `master`, so a later reader of `master` cannot learn from it.

## Decision

Every `git status` probe under `bin/` counts untracked files. `bin/check-untracked-files-no-before-delete` enforces this. It flags three forms on a non-comment line. The value can be `no`, `false`, `off` or `0`, bare or quoted:

- `--untracked-files=no`, and any long prefix git accepts, such as `--untracked=no`
- `status.showUntrackedFiles=no` in any key case, plus the space form `git config status.showUntrackedFiles no`
- `-uno`, also bundled after other short flags such as `-suno`, when the line or the line it continues names `status`

The gate scans every tracked file under `bin/` except the `bin/test-*` harnesses and itself. A line that is correct on purpose ends with `# untracked-ok: <reason>`. An empty reason does not count. The script carries an empty `# gate-backtest-argv:` header, so `bin/gate-backtest` can replay the whole-tree form.

CI runs the gate, with its harness `bin/test-check-untracked-files-no-before-delete`, in the `static-guards` job of `.github/workflows/tests.yml`. The harness runs first in the same step.

## Alternatives Considered

- **Scan only files that name a worktree removal.** Rejected because a cleanliness helper in a sourced library can feed a removal in another file without naming it.
- **Extend `bin/check-relative-path-used-after-cd`.** Rejected because that gate tracks `cd` state per file, and a second rule would strain it.
- **A rule doc alone.** Rejected because the bug passed authoring once and only review caught it.

## Consequences

- Positive: a probe that hides untracked files fails CI before review has to catch it.
- Positive: the gate is a whole-tree scan, so it needs no base ref.
- Negative: a `-uno` split onto a line with no `status` word and no backslash continuation passes.
- Negative: a multi-line Python argv list with `-uno` passes.
- Negative: one more `bin/check-*` gate and one more `bin/test-*` harness to maintain.

## References

- `bin/check-untracked-files-no-before-delete`
- `bin/test-check-untracked-files-no-before-delete`
- `bin/lib/wt-gc-reap.sh`
- `bin/lib/wt-guards.sh`
- `.github/workflows/tests.yml`
