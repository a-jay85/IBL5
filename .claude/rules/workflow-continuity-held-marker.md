---
description: The held-unfixable marker that the post-plan harness's in-run hold-repeat decline writes. Covers what it stores, when it stays active, and how to clear it. Companion to workflow-continuity-detail.md § Engine, split out under ADR-0275.
paths:
  - "tools/postplan-harness/harness/heldmarker.py"
  - "tools/postplan-harness/harness/holdrepeat.py"
last_verified: 2026-12-01
---

# Workflow Continuity: Held-Unfixable Marker

Moved from `workflow-continuity-detail.md` § Engine to keep that file under the lazy byte cap. The in-run hold-repeat decline that writes this marker is described there.

A hold whose condition (3) items are only `UNREALISED-ASSERTION: row` rows gets the same
early decline. The harness re-runs `bin/lib/plan-matrix-assertions` on the pre-merge diff and
declines only when the row set equals the recorded one, the worktree is clean, a fresh fetch
of `origin/master` succeeds, and no missing token from the script's stderr appears in
`origin/master`. Any of those failing means the run proceeds, because a pushed test, an
uncommitted edit or a master merge can realise a row. A hold that mixes MISSING items with
UNREALISED rows keeps the MISSING rule above.

The in-run decline also writes a held-unfixable marker through `harness/heldmarker.py`:
`tools/postplan-harness/out/state/<slug>.held-unfixable.json` in the main checkout, which
`.gitignore` already covers. It stores a hash of condition (3)'s MISSING items and
UNREALISED-ASSERTION rows plus the plan file's mtime. For a hold with UNREALISED-ASSERTION
rows it also stores the branch head SHA and the rows' missing tokens. That marker stays
active only while the head SHA matches, the worktree (when checked from one) is clean, and a
fresh `origin/master` carries none of the tokens. `bin/post-plan-now` reads the head from the
worktree and `bin/pr-cycle` reads it from `headRefOid`. An unknown head means proceed.
Markers written before schema version 2 read as inactive. While the hash and mtime still
match the live hold record, `bin/post-plan-now` exits **8**
before launching anything, and `bin/pr-cycle` Stage 1 skips the PR so its `--max-ready`
slot goes to the next one. The decline DM names the marker. Editing the plan makes it
stale, and so does a later run that arms or holds on a different reason. To clear it by
hand, delete the file. `--force` and `--state-changed` bypass it for one run, and a forced
run that holds on the same reason keeps it. Automouse treats exit **8** as terminal, so a
decline in its resume path never trips the postplan env-breaker. The marker only
suppresses re-runs. It never ticks a matrix row, arms a PR or changes an arming condition.
