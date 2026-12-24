---
description: The post-plan lost-work proof reads the post-rebase tree per branch line instead of comparing numstat rows, so master edits to the same file no longer block; ambiguity still blocks.
last_verified: 2026-12-23
---

# ADR-0174: Lost-work proof compares branch changes against the post-rebase tree

**Status:** Accepted
**Date:** 2026-10-06
**Deciders:** ajaynicolas

## Context

The Phase 2 and Phase 7 lost-work proof (`.claude/review-shared/scripts/lostwork.sh`, ADR-0134 item 3) compared the sorted `git apply --numstat` of the pre-rebase and post-rebase patches. Over 14 days (335 runs) the harness blocked 6 runs on "lost-work proof failed" and 15 on "rebase conflict, human required". Of 12 `TREE DIVERGED` audit logs, 5 were the empty-patch case (owned by the `postplan-merged-noop-hold-reason` work) and 7 were real numstat deltas. Every one of the 7 followed a plain-rebase conflict on the same file. The resolver rewrote hunks, master had edited the same file, and the branch's numstat row legitimately changed. In one run a file's row vanished from the post-rebase diff. In another the run gained a row.

Numstat equality was the wrong invariant. It measured the diff against a moving base. The question the gate exists to answer is whether the branch's changes survived the rebase.

Related: ADR-0134 (conflict auto-resolve and the conjunctive proof gate). This ADR changes the proof's mechanism and leaves the gate's shape alone, so it supersedes nothing.

## Decision

1. The proof reads the post-rebase tree at `HEAD`. For each file entry in the pre-rebase patch, the file must still exist at `HEAD`, or still be absent for a deletion. Every significant added line (one holding a letter or digit) must appear verbatim as a whole line in `HEAD:<path>`. Every significant deleted line that the same entry does not also add must appear fewer times at `HEAD` than at `origin/master`.
2. Absorption is free. A branch line master also landed is present in the tree, so the check passes even though the line left the diff. Gained work never blocks.
3. Ambiguity blocks. A line both sides edited, whose resolution produced a third version, is reported as `LOST:` and the run holds. The guards for a missing argument, an absent or empty patch, an unparseable patch, a git-quoted path, and zero file entries exit 1. An entry made only of insignificant lines (`}`, blank lines) is proved at the file level only.
4. The output contract is unchanged for consumers: `TREE-EQUIVALENT` with rc 0, or `TREE DIVERGED — inspect before pushing` with rc 0, behind the conjunctive stdout-and-rc gate from ADR-0134. New `LOST:` and `CHECKED:` lines come before the verdict.
5. The harness runs the script from the pinned master SHA, so the new proof takes effect for runs that start after this ADR's PR merges. The fixtures in `tools/postplan-harness/tests/test_lostwork_change_level.py` and `bin/test-postplan-arm-conditions` §5.9g pin the behavior table. `tools/postplan-harness/scripts/lostwork-backtest.sh` reconstructs real runs.

The parser also reads entries that carry no `---`/`+++` header lines: binary files, empty new files, mode-only changes, and pure renames. It takes their paths from the `rename from`/`rename to` (or `copy`) headers, or from a `diff --git a/P b/P` line whose two halves match. Any other header shape is unparseable and exits 1.

## Alternatives Considered

- **range-diff.** `git range-diff` compares two commit series. The pre side is a working-tree patch with no series behind it, and it would report every conflict-resolution rewrite as a changed commit. Rejected because it answers whether the commits changed, and the proof needs to know whether the changes survived.
- **patch-id.** `git patch-id --stable` per commit changes whenever any hunk's context changes, so all seven real runs would still block. Rejected for that reason and because one id per side loses the per-line diagnostics.
- **Three-way re-apply.** Re-applying the pre patch with `git apply --3way` onto `origin/master` redoes the rebase and hits the same conflicts. Rejected because it has nothing to compare exactly where the old proof failed.
- **Diff-to-diff lines.** Comparing pre `+` lines against the post diff's `+` lines fails the absorption case, where master landed the same lines and the post diff has no row. Rejected.
- **Resolved-hunk exemption.** Skipping lines inside resolved hunks exempts the exact files where all seven failures occurred, which makes the proof vacuous there. Rejected.

## Consequences

### Backtest

`tools/postplan-harness/scripts/lostwork-backtest.sh` rebuilt the seven numstat-blocked runs from their saved `/tmp` patches on 2026-10-06, with the new proof in place:

```text
KEY | master@run | verdict | lost-lines | PR | proof-at-merge
ci-shell-harness-parallel | - | UNRECONSTRUCTIBLE | - | - | -
css-legacy-markup-styles | 412b19c1a87f65d0a582a64a4800d19114ae072f | BLOCK | 4 | #2515 OPEN | -
google-sheet-oauth-export | - | UNRECONSTRUCTIBLE | - | - | -
jsb-constants-rename | 693442a783855a990e25a5447976859f657df9aa | PASS | 0 | #2796 OPEN | -
leaderboards-hub | - | UNRECONSTRUCTIBLE | - | - | -
phase-rank-order-sync-782 | 2df9ba6700782a57fdfb8d8f91885df19d903119 | BLOCK | 4 | #2817 MERGED | BLOCK
player-module-renames-181-182 | a7e5be387c89648a26d830a25456938bde5cbea7 | BLOCK | 6 | #2775 MERGED | BLOCK
SUMMARY: pass=1 block=3 unreconstructible=3 of 7
```

Per key:

- **jsb-constants-rename.** Flips to pass. The PR is still open, so there is no merge cross-check.
- **css-legacy-markup-styles.** Real catch. All four `LOST:` lines are the branch's `Go Back` link in `ibl5/modules/Player/index.php` with the `mt-2 inline-block` classes. Master had already moved that `echo` into `PlayerActionController.php` with a different class. The resolution kept master's version, so the branch's class change landed nowhere.
- **phase-rank-order-sync-782.** Real catch. The four `LOST:` lines are comment lines and a `mkdir` line the branch added to `ibl5/tests/Cli/CheckDocsCliTest.php`. They are absent from master at run time and from the merge commit, so master never absorbed them. `proof-at-merge=BLOCK` names the same four lines. The record does not show whether a human dropped them on purpose later.
- **player-module-renames-181-182.** Mixed. One `LOST:` line is the `SeasonRosterChangesRepository` class declaration, which both sides edited (master moved the base class to `\Database\BaseMysqliRepository`). That is the accepted fail-closed cost. The other five are false positives in `ibl5/tests/e2e/flows/player-database.spec.ts`. The lines are in the merge-commit tree, but that blob uses CRLF endings and the branch's lines are LF. Exact matching reads the CR-only difference as lost.
- **ci-shell-harness-parallel.** Unreconstructible. No pre or post patch was saved for it.
- **google-sheet-oauth-export** and **leaderboards-hub.** Unreconstructible. Their saved post patches carry PNG snapshot entries that `git apply` rejects without a full index line. A diagnostic retry that excluded `*.png` gave `TREE-EQUIVALENT` for leaderboards-hub (the run that gained a row). It gave a block for google-sheet-oauth-export, with `LOST:` lines in `.claude/rules/codebase-map.md` and `docker-compose.ci.yml`. That block is unconfirmed, because the timestamp-derived master may sit a minute before the real one.

The backtest supports the change. Two of the seven runs the numstat gate blocked did lose branch lines, so those blocks were right, though the numstat delta could not say which lines. The new proof still blocks both and names the lines. Of the rest, one rebuilt run and one diagnostic retry flip to pass, and one block mixes an accepted both-sides edit with the CRLF residual below.

### Accepted residuals

- A line both sides edited holds the run for a human, as condition (14) already does for every auto-resolved conflict.
- A rename's deletion count uses the old path at `origin/master`. A path master lacks counts as zero, which pushes toward a block.
- Whitespace-only or re-indented resolutions block, because matching is exact. That includes a line-ending change: a branch's LF line in a file master stores as CRLF reads as lost, as five player-module-renames-181-182 lines did.
- An added line that already appears elsewhere in the file proves present even if the branch's own copy was dropped. The added-line check tests presence and does not count copies.
- `git range-diff` and `patch-id` stay rejected for the reasons above.

## Addendum — phpstan-baseline.neon absent-path exemption (2026-10-14) <!-- slop-ok -->

The Decision above counts every deleted line of every file against the HEAD tree. From this
date the proof carries a second named exemption, next to the `last_verified:` one, for a single
file: `ibl5/phpstan-baseline.neon`.

- **Rule.** A deleted line of that file is not reported `LOST:` when the 5-line ignore block it
  belongs to names a `path:` that is absent from the HEAD tree, checked as
  `git cat-file -e HEAD:ibl5/<path>` (baseline paths are relative to `ibl5/`). The ignore entry
  has nothing left to ignore, so its disappearance is not lost work.
- **Mechanism.** `lw_neon` in `lostwork.sh` parses both the HEAD copy and the `origin/master`
  copy into blocks. Blocks whose path is absent are removed from both copies before the
  per-line count runs, and each deleted line text is first charged against the removed blocks'
  own lines (capped at the larger of the two copies' counts), so a `count: 1` shared between a
  dead block and a live block is not read as a surviving copy of the live block's deletion.
- **Bound.** A live block's `path:` line can never be charged to a dead block, because a dead
  block's path is absent and a live block's path is present. A dropped deletion of a live block
  therefore still reports at least its `path:` line. Added lines, every other file including
  `ibl5/phpstan-tests-baseline.neon`, and a renamed baseline stay strict.
- **Fail closed.** If either copy does not parse as `parameters:` / `ignoreErrors:` plus
  well-formed blocks, the file is counted exactly as before this addendum. The parser is also
  run against the real baseline in `tools/postplan-harness/tests/test_lostwork_change_level.py`
  so a format change in PHPStan's output turns the exemption off loudly in CI instead of
  silently.
- **What this does not fix.** The run that prompted the change (live-records-hub, 2026-10-13)
  is not released by this rule: its flagged paths still exist at HEAD. Its probable cause is a
  different class, where master already removed entries the branch also removes and duplicated
  line text makes the per-line count read `h >= m`. Fixing that needs per-block identity
  counting; the block parser added here is its foundation. Until then that class still blocks,
  which is the accepted fail-closed side.

## Addendum 2026-10-19: type-change pairs and the stacked-path proof base

Decision 1 says a file entry for a deletion must "still be absent" at `HEAD`. PR #3105
(run `live-automouse-queue-numeric-order-20261018-075009-99132`) showed one input where
that reading is wrong. `git diff` writes a regular-file to symlink change (or the reverse)
as two entries on the same path: `deleted file mode 100644` followed by `new file mode
120000`. The branch replaced `bin/automouse/lib-queue-order` with a symlink; the delete
half found the path at `HEAD` and the proof printed `LOST: deletion lost, still at HEAD:`
against the branch's own tree, with no conflict involved. The conflict ladder then stopped.

Rule change. The parser now records the mode from each `new file mode` header. A deleted
path that is still at `HEAD` is honoured only when the same patch also creates that path
and `git ls-tree HEAD` reports the mode the create header recorded. The create entry's
content check is unchanged (for a symlink the content is its target). Any other case is
still a lost deletion: no create entry, a different mode (the resolver kept the old regular
file), or a retargeted symlink (caught by the create half). This is a narrow widening of
what the gate accepts, keyed to an exact same-path delete+create pair plus a mode match.
No allowlist and no downgrade of `LOST` were added.

Proof base in the stacked path. `bin/wt-new` records `iblBase=master` for every branch, so
`_autoresolve_stacked_rebase` diffed from the local `master` ref, which can sit behind
`origin/master` after a merge-pull. A stale base charges master's own commits to the
branch; a deletion master made and later reversed then reads as a branch deletion. The
stacked path now pins `origin/master` first and, when `iblBase` is an ancestor of it, takes
the pre-patch, the squash parent and the replay upstream from `merge-base(origin/master,
HEAD)`, the same range the plain merge path already used. A true stacked parent that is
not an ancestor keeps the `iblBase` range. For #3105 this was not the cause; it closes the
narrower case the investigation found.

The harness loads the proof from the pinned `origin/master` SHA, so the rule change applies
to runs started after this merges. The conflict ladder
(`tools/postplan-harness/harness/conflict_ladder.py`) runs the same script and inherits it.
The skill engine's conflict phase was retired by the post-plan skill shrink.
Tests: `tools/postplan-harness/tests/test_lostwork_change_level.py` (both type-change directions, the mode-mismatch and retargeted negatives, the unchanged real
lost deletion), `tools/postplan-harness/tests/test_gitad_squash_before_onto.py` (stale
base with a reversed master deletion, a branch deletion still charged, the non-ancestor
parent), and `bin/test-postplan-arm-conditions` §5.9g.

## Addendum 2026-12-23: where the behavior table is pinned

Decision item 5 and the 2026-10-19 addendum cite §5.9g of `bin/test-postplan-arm-conditions`. That script has no such section and no lost-work cases. The proof's fixtures are in `tools/postplan-harness/tests/test_lostwork_change_level.py`, with the stacked-base cases in `tools/postplan-harness/tests/test_gitad_squash_before_onto.py`.

## References

- `.claude/review-shared/scripts/lostwork.sh`: the proof.
- `tools/postplan-harness/harness/adapters/gitad.py`: `_load_lostwork`, `_prove_tree_equivalent`, `prove_lostwork` consume the unchanged contract.
- `tools/postplan-harness/harness/adapters/gitad.py` and `tools/postplan-harness/harness/conflict_ladder.py`: the conflict-resolution path that runs the proof.
- `tools/postplan-harness/tests/test_lostwork_change_level.py`: the behavior table.
- `tools/postplan-harness/scripts/lostwork-backtest.sh`: reconstructs the seven real runs.
- `ibl5/docs/decisions/0134-harness-conflict-autoresolve.md`: the conjunctive gate this proof sits behind.
