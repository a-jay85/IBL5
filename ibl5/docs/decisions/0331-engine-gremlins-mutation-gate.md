---
description: Superseded by ADR-0338. Gremlins mutation testing gated engine/internal/validate, rng and calibrate per PR and weekly until ADR-0338 removed it.
last_verified: 2026-12-09
---

# ADR-0331: Gremlins mutation gate for the Go engine measuring packages

**Status:** Superseded by ADR-0338
**Date:** 2026-12-08
**Deciders:** engine-gremlins-mutation-gate plan

## Context

The Go engine had no mutation testing. Its tests could pass while a flipped `<` or a dropped `+1` went unnoticed. The PHP side already runs Infection, per PR and weekly ([ADR-0145](0145-mutation-pr-required-own-workflow.md), with the green-skip rule from [ADR-0065](0065-mutation-testing-required-gate.md)). The engine's measuring packages decide whether the Go engine matches JSB, so a weak test there hides a parity bug.

## Decision

- **Scope.** Gremlins mutates `engine/internal/validate`, `engine/internal/rng` and `engine/internal/calibrate`. `engine/internal/sim` stays out until the Go engine matches JSB. Sim code and goldens still change on every parity fix, so survivors there would describe engine bugs nobody knows yet.
- **Tool.** Gremlins is pinned at `v0.8.0` in `engine/Makefile` (`GREMLINS_VERSION`), never `@latest`. The Makefile owns the version, the package list (`GREMLINS_PKGS`), the flags and the output dir. Local runs and both CI jobs call `make mutation` or `make mutation-diff`.
- **Gate rule.** Zero unlisted LIVED or NOT COVERED mutants. TIMED OUT counts as killed and NOT VIABLE is ignored. Gremlins' own `--threshold-efficacy` and `--threshold-mcover` are `0`, because a listed equivalent would keep its efficacy under 100. `bin/check-gremlins report` (example) is the single gate.
- **Allowlist.** `engine/gremlins-equivalents.txt` holds one `internal/<pkg>/<file>.go:LINE:COL TYPE # reason` line per equivalent mutant. The reason needs 12+ non-whitespace characters. A full run fails any line whose mutant no longer survives, so the file cannot rot. Whole-file excludes (`--exclude-files`) would hide live mutants next to the equivalent one, so the gate does not use them.
- **Per-PR job.** `Gremlins Go (per-PR diff)` in `.github/workflows/mutation-pr.yml`. It has no job-level `if`, `needs` or `continue-on-error`, so it always reports and rides the `All checks settled` aggregator. `bin/check-composite-contracts` G1 enforces that. `bin/check-gremlins scope` (example) picks the mode: a PR outside the three packages gets a green run with no Go setup, a package change runs `--diff` on the changed packages, and a change to the Makefile, the allowlist or the checker runs the full gate. In diff mode the checker also compares a `--dry-run` listing against the `--diff` report and fails when an added line was never mutated, so a broken path join cannot pass silently. Read the live required checks with `gh api repos/a-jay85/IBL5/branches/master/protection --jq '.required_status_checks.contexts'`.
- **Weekly run.** `Gremlins Go (weekly full)` in `.github/workflows/mutation.yml` runs `make mutation`. `mutation-weekly-dispatch.yml` already dispatches that workflow, and `notify-mutation-failure` sends a Discord alert that names the Gremlins job when it fails or is cancelled.
- **Coverage floor.** `COVER_MIN` moves in `engine/Makefile` and `.github/workflows/engine.yml` together; see Baselines. The old comments claimed a 95.3% total. A 2026-12-08 measurement gave 92.6%.
- **CI parity.** Every Gremlins run sets `JSB_ARCHIVE_DIR=/nonexistent-gremlins-archive`, so a local run sees the same skipped archive tests that CI sees. Code that only archive tests reach gets synthetic tests. A missing archive never justifies an allowlist line.

## Baselines

First run, 2026-12-08, Gremlins v0.8.0, before any new test:

| Package | Killed | Lived | Not covered | Timed out | Not viable | Wall time |
|---------|--------|-------|-------------|-----------|------------|-----------|
| validate | 148 | 56 | 4 | 1 | 0 | 30 s |
| rng | 24 | 2 | 0 | 0 | 0 | 2 s |
| calibrate | 193 | 71 | 43 | 341 | 33 | 3 min 56 s |

With no archive, `go test -v ./internal/calibrate/` reports 1 skipped test.

`COVER_MIN` moves from `90.0` to `92.6`. That is the module total from engine.yml's own `go test -coverprofile` command with no archive, floored to one decimal.

Final run, 2026-12-08, after the new tests, one package at a time:

| Package | Killed | Lived | Not covered | Timed out | Not viable | Wall time |
|---------|--------|-------|-------------|-----------|------------|-----------|
| validate | 200 | 7 | 0 | 2 | 0 | 1 min 23 s |
| rng | 26 | 0 | 0 | 0 | 0 | 3 s |
| calibrate | 154 | 0 | 1 | 488 | 38 | 5 min 28 s |

`engine/gremlins-equivalents.txt` lists 8 lines: the 7 validate survivors, which no input can tell from the original code, and the one calibrate error branch that no input reaches. The checker passes on all three reports. Module coverage rose to 94.6%.

Calibrate has a timeout risk. Most of its mutants time out, and Gremlins counts a timeout as killed. A helper agent judged 18 calibrate mutants equivalent, and all 18 timed out in the final run. On a faster runner they could live instead and fail the gate as unlisted. If that happens, list them with the reasons the helper gave.

The `--diff` probe appended one function to `internal/validate/leaders.go` in a scratch clone and ran `unleash --diff HEAD ./internal/validate` from `engine/`. Gremlins mutated the added line twice (2 NOT COVERED mutants) and skipped the other 209, so git's repo-relative paths join to module files.

## Alternatives Considered

- Put the job in `engine.yml`. Rejected because its path filter gives a non-engine PR no run at all, and composite R1 forbids copying that filter onto the mutation workflows.
- Run the full gate on every PR and filter to added lines afterward. Rejected because it costs the full four-minute calibrate run on every engine PR.
- Use a `.gremlins.yaml` config. Rejected because it would be a second config surface next to the Makefile targets every run already calls.

## Consequences

- Positive: a PR that weakens a measuring-package test fails the per-PR job.
- Positive: a sim-only or non-engine PR gets a green, non-skipped run in seconds.
- Negative: adding `sim` later needs a new ADR plus edits to `SCOPE_RE` in `bin/check-gremlins` (example) and `GREMLINS_PKGS` in `engine/Makefile`.
- Negative: an edit to a non-test file in the three packages can move allowlist line and column keys. The full run then fails those lines as stale until someone updates them.

## Addendum: second calibrate pass (2026-12-09)

The timeout risk above came true. A run on a less loaded machine timed out 3 calibrate mutants, not 488, and 99 lived. Machine load decides whether a slow calibrate mutant times out or lives.

I killed 43 of them with new synthetic tests in `engine/internal/calibrate/*_gremlins_*_test.go`. The other 52 are equivalent, so `engine/gremlins-equivalents.txt` now lists 60 lines. Most of the 52 fall into three groups:

- A mutation shifts one factor of a covariance by a per-season constant, but its partner factor is demeaned and sums to zero within each season.
- A sort comparator orders distinct map keys, so `<` and `<=` give the same order.
- A boundary where equality assigns the value the variable already holds.

The checker changed in three ways:

- A TIMED OUT mutant no longer makes its allowlist line stale. A timeout says nothing about whether the mutant is equivalent, so the line stays valid when load hides the survivor.
- An uncaught exception now exits 3. Exit 1 stays reserved for findings.
- `scope` keeps the package order from `ALL_PKGS`, so an unknown package name stays visible in its output.

Calibrate run, 2026-12-09, after the new tests: 553 killed, 47 lived, 1 not covered, 42 timed out, 38 not viable, 3 min 59 s. `bin/check-gremlins report --mode full` (example) passes on it. Every calibrate mutant has now lived or been killed in at least one run, except 3 that turn a loop counter into an endless loop (`freeze.go:270:28`, `freeze.go:316:25`, `research.go:172:32`). Those 3 time out on every machine. A CI runner could still surface a survivor that no local run showed, and the fix then is a kill test or an allowlist line.

## Addendum: superseded by ADR-0338 (2026-12-09)

[ADR-0338](0338-engine-tests-replay-first.md) removed this gate, its files and the coverage floor until the Go engine matches JSB, and commits e3cbb468d and 7099a59b4 still hold the deleted files. ADR-0338 lists the restore steps.
