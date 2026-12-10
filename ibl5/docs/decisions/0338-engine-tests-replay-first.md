---
description: Until the Go engine matches JSB, the JSB replay is its only game-logic gate. The coverage floor and Gremlins mutation testing come off, and this ADR lists the steps that restore them at parity. Supersedes ADR-0331.
last_verified: 2026-12-09
---

# ADR-0338: Engine tests until JSB parity: replay first

**Status:** Accepted
**Date:** 2026-12-09
**Deciders:** owner (2026-12-09), engine-tests-replay-first plan
**Supersedes:** ADR-0331

## Context

[ADR-0331](0331-engine-gremlins-mutation-gate.md) (#4643, commit e3cbb468d) gated engine `validate`, `rng` and `calibrate` with Gremlins and set a module coverage floor of 92.6%. #4651 (commit 7099a59b4) added a fake-sim seam in `research.go` for two of the mutation tests. On 2026-12-09 the owner decided that until the Go engine matches JSB, the JSB replay (the first-miss ratchet in the parity loop) is the only test that can stop a game-logic fix. A test that pins today's Go output encodes behavior that the next parity fix may change on purpose.

## Decision

- Delete the 12 mutation test files from #4643 and the #4651 fake.
- Remove `bin/check-gremlins` (example), `engine/gremlins-equivalents.txt` (example), the per-PR job in `.github/workflows/mutation-pr.yml`, the weekly job in `.github/workflows/mutation.yml`, the `tests.yml` exclusions step and composite contract G1.
- Remove the coverage floor from `.github/workflows/engine.yml` and `engine/Makefile`. The Engine check runs plain `go test ./...`.
- Keep every other engine test, including `TestGolden`, the trace-pinned tests and the rng replay-boundary tests.
- Leave `bin/check-plan` and the plan skill as they are, because no plan gate requires an engine Go test row.

## Restore at parity

1. Add goldens derived from JSB output for the sim.
2. Re-add Gremlins from commit e3cbb468d. Take the gate script and the equivalents list with `git checkout e3cbb468d -- <path>`. Then re-apply that commit's Makefile, workflow, composite-contract and test-harness hunks by hand from `git show e3cbb468d -- <path>`. Never check out those whole files, because they will have moved on. Bring back only the deleted mutation tests that still pass against the parity engine. The `research.go` seam and its fake are in commit 7099a59b4.
3. Run the full Gremlins pass on each package and refresh the allowlist, because line numbers will have moved.
4. Measure the total with `go test -coverprofile=cover.out ./...` and set the floor in `engine.yml` and `engine/Makefile` to that total.
5. Write an ADR that supersedes this one.

## Alternatives Considered

- A floor scoped to rng, backup and cmd/jsbreplay. Rejected because the owner chose full removal, and a scoped floor needs per-package parsing kept in sync in two files.
- Keep the mutation tests as plain tests without the gate. Rejected because they pin today's non-JSB output.
- Keep the fake-sim seam. Rejected because no caller is left, and golangci-lint reports the fake as unused.

## Consequences

- Positive: parity fixes no longer have to edit tests written to kill mutants.
- Positive: CI drops the per-PR Gremlins job (45-minute timeout) and the weekly run.
- Negative: a game-code regression that the replay misses can reach master until parity.
- Negative: coverage of the measuring tools is no longer gated.

## Supersedes

ADR-0331. This ADR removes its mutation gate and its coverage floor until the Go engine matches JSB.

## References

- `.claude/rules/engine-go.md`
- `engine/.claude/rules/engine-context.md`
- `engine/Makefile`
- `.github/workflows/engine.yml`
