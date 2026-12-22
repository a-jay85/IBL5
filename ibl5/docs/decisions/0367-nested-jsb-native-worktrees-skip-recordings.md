---
description: "New nested jsb-native worktrees leave parity/recordings off disk through a sparse checkout. bin/jsb-native-wt makes them by hand, with the pattern file that T3 also reads."
last_verified: 2026-12-21
---

# ADR-0367: Nested jsb-native worktrees skip recordings

**Status:** Accepted
**Date:** 2026-12-21

## Context

Work on the private jsb-native repo happens in a worktree nested inside an IBL5 worktree (ADR-0357). Each one held its own copy of `parity/recordings`, about 2.7 GB, and most of that work never reads a recording. T3 makes some of these worktrees. Agents made the rest by typing `git worktree add`, since `bin/wt-new` does not make them.

## Decision

A new nested jsb-native worktree leaves `parity/recordings` off disk through a git sparse checkout. The recordings stay in git and in the main checkout. The pattern file that `t3.json` names on jsb-native `origin/main` is the only list of left-out paths, and T3 reads the same file. Make a worktree by hand with `bin/jsb-native-wt <ibl5-worktree> <branch>`, and pass `--with-recordings` when the work reads or adds recordings. `bin/test-jsb-native-wt` checks the helper in CI.

## Alternatives Considered

- **APFS clone of the main checkout's recordings**. Rejected because: T3 has no step between its checkout and the first turn, so git writes the full copy first.
- **Link to the main checkout's recordings**. Rejected because: a write through the link would change the only live copy.
- **A git `post-checkout` hook**. Rejected because: it runs after git has written the files.
- **A flag on `bin/wt-new`**. Rejected because: agents often learn they need jsb-native after the worktree exists, and T3 worktrees never go through `bin/wt-new`.

## Consequences

- Positive: each new nested worktree takes about 2.7 GB less disk.
- Positive: a commit from a sparse worktree keeps every recording.
- Negative: a tool that reads recordings finds none until someone runs `git -C <worktree>/jsb-native sparse-checkout disable`.
- Negative: the helper makes a full checkout when jsb-native `origin/main` has no `t3.json`.

## References

- `bin/jsb-native-wt`
- `bin/test-jsb-native-wt`
- `.claude/rules/workflow-continuity-detail.md`
- `ibl5/docs/decisions/0357-jsb-native-tests-before-merge.md`
