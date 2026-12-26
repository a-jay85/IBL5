---
description: CI runs only the bin/test-* harnesses whose derived coverage names a path the PR changed, picked once by the harness-select job in tests.yml, and falls back to every harness on any shared path, unclaimed path, push, a re-run (any run attempt above 1), or failed diff.
last_verified: 2026-12-22
---

# ADR-0261: Run only the shell harnesses a PR's changed files can affect

**Status:** Accepted
**Date:** 2026-11-17
**Deciders:** ajaynicolas
Related: ADR-0150 (parallel shell harnesses), ADR-0186 (memo-only CI gating), ADR-0253 (prefire shell stage)

## Context

The three `harness-tests` legs are the CI critical path. On 2026-11-16 each leg took 300 to 460 s, against about 100 s for PHPUnit. Every PR ran all 164 harnesses, including PRs that touched only PHP under `ibl5/classes`, which no harness reads. ADR-0186 rejected hand-kept lists of which tests a path needs, because such a list goes stale the day someone adds a read and forgets the list.

## Decision

A new `harness-select` job in `.github/workflows/tests.yml` runs `bin/run-shell-harnesses --select-from-merge` once per run. Every `harness-tests` leg and every `harness-tests-isolated` step reads its output and runs only the harnesses it names. The rules live in `bin/lib/harness-select.sh`:

- The scan derives each harness's coverage from the repo paths its script names, followed through every script it calls. It also adds the extra arguments its `.github/workflows/harness-legs.txt` line passes.
- A harness whose scripts read a path the scan cannot see (a `git ls-files`, a glob, a `find`) is always-run.
- `bin/lib/harness-covers.txt` holds widen-only overrides. An `inert` line names paths that select nothing when no harness claims them. A `bin/test-NAME` (example) line adds paths to one harness. No line can make a harness skip.
- The changed paths come from `git diff HEAD^1 HEAD` on the merge checkout, so a stacked PR diffs against its own base.
- Every harness runs when the event is not `pull_request`, the run attempt is above 1 (each harness job picks ALL itself, so "Re-run failed jobs" runs every harness too), HEAD is not a merge commit, the diff fails, the list is empty, or a changed path sits under `bin/lib/`, `.github/`, `bin/run-shell-harnesses`, or the repo top level. A changed path that no harness claims and no `inert` line covers also runs every harness.
- `bin/run-shell-harnesses --check-coverage` fails an override line that names a missing path, a missing harness, or a glob. The selector's fixture cases run first in the `harness-select` job as `--self-test`, and a failed selection falls back to every harness with a warning.

## Relation to ADR-0186

No hand-kept list decides what skips. The scan reads coverage from the harness scripts themselves, so a new harness is covered when it lands. The override file can only add paths, so a stale override costs CI time and never a missed test.

## Phase findings

`bin/lib/harness.sh` reads only mktemp fixtures. Every dynamic-read match in it is a comment or a shellcheck directive. Its one `source` loads `bin/lib/usage-test-isolation.sh`, and a change there already runs every harness because it sits under `bin/lib/`. So `hs_force_all` needs no extra path.

The coverage guard on 2026-11-17 printed `coverage: map OK (139 always-run, 25 narrow harnesses, 4 inert paths)`. Most harnesses are always-run today because one of their scripts uses a command on the dynamic-read list (`HS_DYNAMIC_RE` in `bin/lib/harness-select.sh`). Each one that gets a literal read list moves to narrow on its own.

## Alternatives Considered

- **A hand-written map from path to harness.** Rejected because: ADR-0186 bans lists that decide what skips.
- **A workflow `paths:` filter.** Rejected because: a required check with a path filter leaves PRs pending forever (`.claude/rules/ci-gotchas.md`).
- **Selection per leg.** Rejected because: three legs would each diff and scan, and the isolated job would need its own copy.

## Consequences

- Positive: a PHP-only PR runs only the always-run harnesses, and a narrow-path PR runs the harnesses that name its paths.
- Positive: the `harness-select` log lists each harness as run or skip with the reason.
- Negative: a harness that reads a path built entirely from variables, with no literal prefix, is a gap the scan cannot see. `bin/lib/harness-select-replay` replays merged PRs against the current scan and fails when a harness that failed in CI would have been skipped.
- Negative: the job adds one checkout and about 15 s of self-test before the legs start.

## References

- `bin/lib/harness-select.sh`
- `bin/lib/harness-covers.txt`
- `bin/lib/harness-select-replay`
- `bin/run-shell-harnesses`
- `.github/workflows/tests.yml`
- `.github/workflows/harness-legs.txt`

## Addendum 2026-12-22: proven non-readers skip inert-only PRs

When every changed path sits under an `inert` line of `bin/lib/harness-covers.txt`, an always-run harness is skipped only if `bin/lib/harness-inert-nonreaders.txt` holds its name. A harness that is unlisted, new, or missing from the file runs. The Decision section says no line of `harness-covers.txt` can make a harness skip. That still holds for the `bin/test-NAME` (example) lines, but an `inert` line now can. `bin/run-shell-harnesses --probe-inert` generates the list. Nobody adds a line by hand, so the ADR-0186 objection to hand-kept skip lists still holds.

**Proof on every other run.** The `harness-tests` legs pass `--inert-tripwire`. Each worker then has its own depth-1 checkout, where each inert directory is a symlink. A listed harness runs in a free checkout, and the access times are set back to an old value before each one. After the harness exits, `bin/lib/inert-tripwire.sh` checks those times. A changed time fails that harness with exit 97, or with its own code if it already failed. The leg then exits 1 and names the line to delete. Making a listed harness read an inert directory takes an edit outside those directories, and that PR runs every always-run harness. A canary proves each wire fires on the runner's filesystem before any harness starts.

**What the wires see.** They see a read, a stat or a listing inside an inert directory, a listing of `ibl5`, and a read of the git index or of an object file. `find` and `du` stop at a symlink they are given by name, so each checkout puts a small wrapper for both at the front of `PATH` that steps through the link first.

**Limits.**

- A read that did not happen in a run is not seen. If a condition first holds on an inert-only PR, the harness is skipped there, and the next full run fails on the read.
- Content fetched over the network is not seen.
- A harness that only learns that `ibl5/classes` exists, as `ls -d` does, does not trip.
- A harness that resets `PATH` and then runs `find` or `du` on the exact directory name does not trip. No listed harness did this in the probe, which also wrapped `/usr/bin/find` and `/usr/bin/du`.

**Numbers on 2026-12-22.** The list holds 97 harnesses, worth 1647 s of the legs' 4690 s of script time. Five merged inert-only PRs replay as follows:

| PR | Harnesses before | Harnesses after |
|----|------------------|-----------------|
| #5018 | 195 | 98 |
| #5026 | 197 | 100 |
| #5031 | 195 | 98 |
| #5032 | 195 | 98 |
| #5035 | 197 | 100 |

`bin/test-pr-cycle-tick` (470 s) and the three `bin/test-check-plan` shards (355, 329 and 268 s) still run, so they set the wall time of an inert-only PR. A replay of the last 60 merged PRs shows no miss. Its first pass flagged `bin/test-check-docs`, which failed on #5031 and #5035 because master was broken until #5029. That harness takes 2 s, so it stays off the list. `bin/test-code-slice-review` also stays off, because its `--live` mode reads `ibl5/classes`.

**Refresh.** Deleting a line is always safe. Adding one needs a probe on Linux, from a committed tree with the tools the CI legs have (zsh, PHP, Bun, Node, `gh`): `bin/run-shell-harnesses -j 4 --probe-inert <out-file>`. It installs the pinned shfmt itself. Replace the entries below the marker line with the output, minus the two harnesses named above.

The harnesses in the `harness-tests-isolated` job stay always-run, because their steps call the scripts directly and never enter a tripwire checkout.
