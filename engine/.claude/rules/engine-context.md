---
description: Go/RE development context for the JSB native engine under engine/ — Makefile targets, the testing stance until JSB parity, the pinned-toolchain rationale, module layout, and where engine STATE vs runtime-behavior facts vs RE artifacts live. Fires on any engine/ file interaction.
last_verified: 2026-12-09
---

# Engine Development Context (Go / RE)

Scope: how to build, test, and cite sources when working in `engine/`. This is **process context, not state** — engine STATUS (open J-items, current frontier, NOT-A-LEVER traps) lives only in `a-jay85/IBL5-backlog`; runtime-behavior facts live only in the master reference. Do not restate either here — the companion-memory split-brain was deliberately eliminated (see `engine/.claude/rules/jsb-engine-post-work.md`).

## Build & test (engine/Makefile — mirrors `.github/workflows/engine.yml`)

- `make build` → `./bin/jsbsim`; `make vet`; `make test` (`go test ./...`).
- `make fmt-check` (gofmt); `make lint` (golangci-lint **v2.x** — install and run it locally
  before merging, since auto-merge can race ahead of the CI lint job and redden master).
  `.github/workflows/engine.yml` pins **two independent things**: the GitHub Action
  (`golangci/golangci-lint-action@ba0d7d2… # v9.3.0`) and, separately, the linter binary it
  runs (`with: version: v2.12.2`). The one to install locally is the **binary** pin, `v2.12.2`.
- `make golden-update` (`go test ./internal/sim -run Golden -update`) regenerates the golden-master snapshot **only after an intentional output change**.

## Testing until JSB parity

Until the Go engine matches JSB, the JSB replay is the only test that can stop a game-logic fix. The engine has no coverage floor and no mutation gate until then. Every existing test stays, and the measuring-tool tests (rng, backup, cmd/jsbreplay) can grow. At parity, add JSB-derived goldens first, then restore the floor and mutation testing per ADR-0338. Full stance: `.claude/rules/engine-go.md` § Testing until JSB parity.

## Pinned toolchain (go.mod)

`go 1.22`, `toolchain go1.26.3` — pinned so seedable-PRNG golden snapshots are byte-reproducible across machines/CI (`math/rand/v2` consumption is not guaranteed identical across minor Go versions). Do not bump the toolchain without regenerating and reviewing goldens.

## Module layout (`github.com/a-jay85/IBL5/engine`)

- `cmd/`: `jsbsim`, `jsbcalibrate`, `jsbvalidate`.
- `internal/`: `sim`, `calibrate`, `validate`, `result`, `rng`, `bundle`, `backup`.
