---
description: Go/RE development context for the JSB native engine under engine/ — Makefile targets, the pinned-toolchain rationale, module layout, and where engine STATE vs runtime-behavior facts vs RE artifacts live. Fires on any engine/ file interaction.
last_verified: 2026-12-25
---

# Engine Development Context (Go / RE)

Scope: how to build, test, and cite sources when working in `engine/`. This is **process context, not state** — engine STATUS (open J-items, current frontier, NOT-A-LEVER traps) lives only in `a-jay85/IBL5-backlog`; runtime-behavior facts live only in the master reference. Do not restate either here — the companion-memory split-brain was deliberately eliminated (see `engine/.claude/rules/jsb-engine-post-work.md`).

## Build & test (engine/Makefile — mirrors `.github/workflows/engine.yml`)

- `make build` → `./bin/jsbsim`; `make vet`; `make test` (`go test ./...`).
- `make fmt-check` (gofmt); `make lint` (golangci-lint **v2.x** — install and run it locally
  before merging, since auto-merge can race ahead of the CI lint job and redden master).
  `.github/workflows/engine.yml` pins **two independent things**: the GitHub Action
  (`golangci/golangci-lint-action@7ea8a6a… # v10.0.0`) and, separately, the linter binary it
  runs (`with: version: v2.12.2`). The one to install locally is the **binary** pin, `v2.12.2`.
- `make cover` enforces `COVER_MIN` at a 92.6% floor. The floor is a ratchet: raise it as coverage improves, never lower it.
- `make mutation` runs Gremlins on validate, rng and calibrate and gates it with `bin/check-gremlins` (ADR-0331).
- `make golden-update` (`go test ./internal/sim -run Golden -update`) regenerates the golden-master snapshot **only after an intentional output change**.

## Pinned toolchain (go.mod)

`go 1.22`, `toolchain go1.26.3` — pinned so seedable-PRNG golden snapshots are byte-reproducible across machines/CI (`math/rand/v2` consumption is not guaranteed identical across minor Go versions). Do not bump the toolchain without regenerating and reviewing goldens.

## Module layout (`github.com/a-jay85/IBL5/engine`)

- `cmd/`: `jsbsim`, `jsbcalibrate`, `jsbvalidate`.
- `internal/`: `sim`, `calibrate`, `validate`, `result`, `rng`, `bundle`, `backup`.
