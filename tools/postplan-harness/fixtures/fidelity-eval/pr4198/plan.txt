---
impl_model: sonnet
auto_merge: false
hold_trigger: trace-pinned
---
# Port the scaled-draw routine (parity row pl-0025) into bucketweights.go, pinned by a trace test

Shared context: `/Users/ajaynicolas/claude-plans/jsb-port-pl-0025-shared-context.md` (exploration pointers and resolved decisions; this plan references it and does not restate it).

## Phase 1: Add the scaled-draw helper and route the floor branch through it

**Tier:** self

**Pre-impl characterization (matrix row 1).** Before any edit, run `cd engine && go test -count=1 ./internal/sim` on the untouched worktree and confirm `ok`. This locks the golden stream and the existing `TestBucketWeights_*` tests as the baseline.

**Change.** In `engine/internal/sim/bucketweights.go`, add one unexported helper directly above the `bucket3Weight` doc comment, and make the floor branch call it.

Edit anchor (unique, the doc comment that opens `bucket3Weight`):

```go
// bucket3Weight: half-court adds the raw signed hca, then e90 = mq*0.25 + e88,
```

Insert immediately above that line:

```go
// scaledDraw returns one uniform draw from r multiplied by scale. It takes
// exactly one draw. JSB uses this one-draw scaled uniform at many call sites;
// the trace-pinned test checks the draw count and the raw value against the
// native capture.
func scaledDraw(r *rng.RNG, scale float64) float64 {
	return r.Float64() * scale
}

```

Edit anchor (unique, the floor-branch return inside `bucket3Weight`; quote the code only, the trailing comment on that line is replaced too):

```go
		return r.Float64() * andOneBucketFloor
```

Replace that whole line, trailing comment included, with:

```go
		return scaledDraw(r, andOneBucketFloor) // floor redraw: U[0, andOneBucketFloor)
```

The new trailing comment names no routine and no address. Leave every other comment in the file as it is (out of scope).

**Reuse.** `rng.RNG.Float64()` (`engine/internal/rng/rng.go:29`) is the existing draw; the helper wraps it and adds nothing. The constant `andOneBucketFloor` (line 136) stays unchanged. No fitted constant moves.

**Behavior.** Identical arithmetic and identical draw count, so the PCG stream and every golden file under `engine/internal/sim/testdata/` stay byte-identical.

**Post-impl checks (matrix rows 2, 5, 6, 7).** Phase 2 lands the floor-branch unit test (row 2). Rerun the full package (row 5), confirm testdata has no diff (row 6), and run `go vet` (row 7).

## Phase 2: Add the trace-pinned exact-equality test over every capture record

**Tier:** Sonnet (inline — one new test file written from the full recipe below, under the ~15K packet bar)

**Change.** Create `engine/internal/sim/tracepinned_pl0025_test.go` — NEW, package `sim` (internal test, so it can call the unexported `scaledDraw` and `bucket3Weight`). Write it exactly as below. No `Header.Function` assertion, no routine name, no address, and no capture values in comments or literals.

```go
package sim

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

type pl0025In struct {
	Args  []int64 `json:"args"`
	Param float64 `json:"param"`
	Rand  []int   `json:"rand"`
}

type pl0025Out struct {
	Ret int `json:"ret"`
}

// TestTracePinnedPl0025ScaledDraw replays every captured call through
// scaledDraw and checks the draw count and the raw value used.
func TestTracePinnedPl0025ScaledDraw(t *testing.T) {
	jsbtrace.SkipIfAbsent(t, "pl-0025.jsonl")
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	floorHits := 0
	for i, rec := range c.Records {
		var in pl0025In
		var out pl0025Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Args) < 4 || len(in.Rand) == 0 {
			t.Fatalf("record %d: short args or empty rand", i)
		}
		bits := uint64(uint32(in.Args[3]))<<32 | uint64(uint32(in.Args[2]))
		if math.Float64frombits(bits) != in.Param {
			t.Fatalf("record %d: scale words do not match param", i)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		_ = scaledDraw(r, in.Param)
		draws := r.Draws()
		if len(draws) != len(in.Rand) {
			t.Fatalf("record %d: draws = %d, captured %d", i, len(draws), len(in.Rand))
		}
		if draws[0].Value != out.Ret {
			t.Fatalf("record %d: draw value %d, captured %d", i, draws[0].Value, out.Ret)
		}
		if in.Param == andOneBucketFloor {
			floorHits++
		}
	}
	if floorHits == 0 {
		t.Fatal("no captured call uses the and-one floor scale")
	}
}

// TestBucket3WeightFloorUsesScaledDraw pins that the floor branch takes one
// draw scaled by andOneBucketFloor and the positive branch takes none.
func TestBucket3WeightFloorUsesScaledDraw(t *testing.T) {
	r, err := rng.NewReplay([]int{16384})
	if err != nil {
		t.Fatal(err)
	}
	if got := bucket3Weight(0, -1, 0, false, r); got != 0.5*andOneBucketFloor {
		t.Fatalf("floor branch = %v, want %v", got, 0.5*andOneBucketFloor)
	}
	if n := len(r.Draws()); n != 1 {
		t.Fatalf("floor branch draws = %d, want 1", n)
	}

	rh, err := rng.NewReplay([]int{16384})
	if err != nil {
		t.Fatal(err)
	}
	if got := bucket3Weight(0.5, 0, -10, true, rh); got != 0.5*andOneBucketFloor {
		t.Fatalf("half-court floor = %v, want %v", got, 0.5*andOneBucketFloor)
	}
	if n := len(rh.Draws()); n != 1 {
		t.Fatalf("half-court floor draws = %d, want 1", n)
	}

	rp, err := rng.NewReplay([]int{16384})
	if err != nil {
		t.Fatal(err)
	}
	want := 4*d90MakeShareQuarter + 0.5
	if got := bucket3Weight(0.5, 4, 0, false, rp); got != want {
		t.Fatalf("positive branch = %v, want %v", got, want)
	}
	if n := len(rp.Draws()); n != 0 {
		t.Fatalf("positive branch draws = %d, want 0", n)
	}
}
```

**Type fit-ups the implementer may need.** If `rng.Draw.Value` is a type other than `int`, convert `out.Ret` to that type in the comparison. If `jsbtrace.MustLoad` returns a pointer, the `c.Records` loop works unchanged. Change nothing else in the recipe.

**Reuse.** `jsbtrace.SkipIfAbsent` and `jsbtrace.MustLoad` (`engine/internal/jsbtrace/jsbtrace.go:187-211`) load the capture from `captureDir()`, which honors `JSB_TRACE_CAPTURE_DIR` and defaults to `engine/testdata/jsb-captures`. `rng.NewReplay` and `(*rng.RNG).Draws()` (`engine/internal/rng/replay.go:40,52`) replay the captured raw value and log each draw. An extra draw panics with `ExhaustedError`, so a helper that draws twice fails loudly.

**Post-impl checks (matrix rows 2, 3, 4).** Run the floor-branch unit test, the trace test with the capture dir set (expects `--- PASS`), and the trace test with the var unset (expects `--- SKIP`).

**Negative check.** Apply the row-3 mutation from `## Executable Mutations` (a second draw inside `scaledDraw`), rerun row 3, see it fail, restore the line.

## Phase 3: Record the trace-pinned evidence and run the pre-fire check

**Tier:** self (direct Bash; a failing record or check needs judgment to read)

**No diff:** this phase hand-edits no file; the existing recorder writes and commits its own evidence artifact.

1. Record the evidence (matrix row 8). The recorder must run from `tools/postplan-harness`; it fails from the repo root.

```bash
cd tools/postplan-harness && python3 -m harness.trace_pinned record \
  --branch jsb-port-pl-0025 \
  --test ./internal/sim:TestTracePinnedPl0025ScaledDraw \
  --capture pl-0025.jsonl --capture-host jsb-native \
  --ported engine/internal/sim/bucketweights.go
```

The evidence file it writes is committed on purpose; it is the input the pre-fire check reads. The capture itself stays in jsb-native, and this plan adds or edits no capture.

2. Run the matrix-assertion check per `.claude/rules/workflow-continuity-prefire.md` § Matrix check.

3. Last pre-fire step, after every matrix row is green:

```bash
cd tools/postplan-harness && python3 -m harness.trace_pinned check \
  --branch jsb-port-pl-0025
```

It must report ok. It holds the PR when the pinned test executes no added line of a `--ported` file; Phase 2 calls `scaledDraw`, whose body is an added line in `engine/internal/sim/bucketweights.go`, so the check has a line to see. On a non-ok result, do not fire `bin/post-plan-now`; leave the tree dirty and report the check output.

## Must preserve

- `engine/internal/sim/bucketweights.go` guard: `if halfCourt {` still adds `hcaRaw` to `e88` before the floor test (row 2 half-court case covers it).
- `engine/internal/sim/bucketweights.go` guard: `if e90 <= 0 {` still gates the floor redraw, and a positive `e90` still returns with zero draws (row 2 positive case covers it).
- `engine/internal/sim/bucketweights.go` behavior: the floor branch takes exactly one `Float64()` draw, so the seeded PCG stream and `engine/internal/sim/testdata/golden.json` stay byte-identical (rows 5 and 6).

## Critical Files

- `engine/internal/sim/bucketweights.go` (modify: add `scaledDraw`, route the floor branch through it, rewrite that line's trailing comment)
- `engine/internal/sim/tracepinned_pl0025_test.go` — NEW (Create: trace-pinned test plus floor-branch unit test)
- `engine/internal/sim/bucketweights_test.go` (unchanged)
- `engine/internal/sim/testdata/golden.json` (unchanged)
- `engine/internal/jsbtrace/jsbtrace.go` (reference)
- `engine/internal/rng/replay.go` (reference)
- `engine/internal/rng/rng.go` (reference)


## Architectural trade-offs

- **Helper in the ported file vs. a test-only PR.** Chosen: a behavior-neutral `scaledDraw` in `engine/internal/sim/bucketweights.go` that the floor branch and the test both call. Rejected: a test that replays the capture through its own `r.Float64() * scale` expression. That test restates production logic, passes with production reverted, and executes no added line of the `--ported` file, so `harness.trace_pinned check` would hold the PR.
- **Keep the engine's `Float64()` mapping vs. switching to `Raw()/32768`.** Chosen: keep `Float64()`. The PCG `Float64()` and `Raw()/32768` produce different values from the same seed, so a switch shifts the seeded stream and breaks the byte-identical golden files. The capture holds the raw draw only, so it gives no evidence for either scale formula (see Approach, data limitation).
- **Replay every record vs. only the 31 at scale 0.03.** Chosen: every record. The routine is one generic scaled uniform draw used at many sites, and each of the 34490 records exercises the same one-draw contract the helper must meet. A `floorHits` counter still ties the run to this file's call site: it fails when no record uses `andOneBucketFloor`, which also catches a retuned constant.
- **Record-count literal.** The test asserts a non-empty capture and a non-zero floor count. It does not pin the measured count of 34490, because that count is a property of one capture run and the hard constraints keep capture content out of IBL5 files.

## Approach

Add `scaledDraw(r, scale)` as a one-line wrapper over `r.Float64() * scale`, route `bucket3Weight`'s floor branch through it, and pin it with a Go test that replays all 34490 capture records through `rng.NewReplay` and asserts the draw log matches the capture exactly. The main alternative, a test-only PR that copies the expression, is rejected because it pins nothing in production and the harness check holds it (see Architectural trade-offs). Prior-art check: clean. No `pl-0025` or `Pl0025` Go symbol, PR, commit, or plan file exists.

**Implementation change (2026-11-23).** The helper became `scaledDraw(u, scale float64) float64 { return u * scale }` and the floor line became `return scaledDraw(r.Float64(), andOneBucketFloor)`. With the draw inside the helper, `TestDrawSitesCoverEveryCallSite` (an AST scan of every function that calls `Float64`/`Raw`/`IntN`) forces a new `sim.scaledDraw` key into `engine/internal/sim/drawsites.go` and renames the replay caller. `harness.trace_pinned record` then refuses `drawsites.go` as an undeclared engine file, and declaring it fails coverage because a package-level map entry has no cover counter. The trace test now also replays each floor-scale record through `bucket3Weight`'s floor branch and asserts one draw with the captured raw value, which exercises the changed floor line. Row 3's mutation now adds a second draw on that line.

**DATA LIMITATION.** In every capture record `out.ret` equals `in.rand[0]`. The capture stores the raw integer draw that the routine consumed and omits the double it returns. What the capture pins: each call takes exactly one `rand()` draw, and which raw value that draw used. What it leaves unpinned: the scale formula (`raw/32768*scale` or another mapping). The engine keeps its existing `Float64()` mapping. Follow-up, out of scope here: recapture this routine with the float return value recorded, then extend the test to assert the returned double. This is a recorded data limitation with a named follow-up; it is no design fork and adds no owner-held hold token.

**Hold rationale.** The caller's hard constraint names `hold_trigger: trace-pinned` alone, with `auto_merge: false` (the orchestrator writes the frontmatter). `harness.trace_pinned check` clears that hold with no reviewer once the recorded evidence verifies, so Phase 3 records the evidence and runs the check as the last pre-fire step.

**Surfaces.** No security surface (no SQL, POST endpoint, auth gate, or rendered output), no schema change, no UI. This is Go engine code plus one Go test file, so the matrix has no PHPUnit rows and the plan carries no `## Required Test Methods` section.

## Verification Matrix

| # | What to verify | Test type | Timing | Test file / location |
|---|---------------|-----------|--------|---------------------|
| 1 | The sim package (golden comparison and every `TestBucketWeights_*` test) passes on the untouched tree; this baseline fails if an edit adds a draw on a path the golden games reach, because the extra draw shifts the seeded stream | CLI-executable | pre-impl (characterization) | `cd engine && go test -count=1 ./internal/sim` |
| 2 | The floor branch returns `0.5*andOneBucketFloor` after one draw, fails if the floor call passes `d90MakeShareQuarter` in place of `andOneBucketFloor`; the half-court case reaches the floor, fails if `e88 += hcaRaw` is deleted; the positive branch returns `e90` with zero draws, fails if `if e90 <= 0` becomes `if e90 <= 100` | CLI-executable | post-impl | `cd engine && go test -count=1 -v -run '^TestBucket3WeightFloorUsesScaledDraw$' ./internal/sim` |
| 3 | With the capture dir set, one `--- PASS`: every record takes exactly one draw and that draw's value equals `out.ret`, fails if the floor line takes a second draw (replay exhausts inside `bucket3Weight`); at least one record uses `andOneBucketFloor`, fails if that constant changes from 0.03; the scale-word cross-check on `args[2]`/`args[3]` is an input precondition with no production line to mutate | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -v -run '^TestTracePinnedPl0025ScaledDraw$' ./internal/sim` |
| 4 | With `JSB_TRACE_CAPTURE_DIR` unset, `captureDir()` falls back to `engine/testdata/jsb-captures`, which lacks the capture, so the run prints `--- SKIP` and no `--- FAIL`; fails if the `SkipIfAbsent` call is dropped, because `MustLoad` then fails the test (mutation-prose: the skip path lives in jsbtrace, outside the ported file) | CLI-executable | post-impl | `cd engine && env -u JSB_TRACE_CAPTURE_DIR go test -count=1 -v -run '^TestTracePinnedPl0025ScaledDraw$' ./internal/sim` |
| 5 | The sim package, golden comparison included, still passes after the change; fails if the floor branch gains a draw on a path the golden games reach (mutation-prose: golden reach of the floor branch is unmeasured, so no one-line mutation is known to flip it) | CLI-executable | post-impl | `cd engine && go test -count=1 ./internal/sim` |
| 6 | Every file under `engine/internal/sim/testdata/` is byte-identical to `origin/master`; fails if any golden file is regenerated or edited (mutation-prose: asserts a diff property of data files with no executed code) | CLI-executable | post-impl | `git diff --exit-code --stat origin/master -- engine/internal/sim/testdata/` |
| 7 | `go vet` and `gofmt` are clean for the sim package; fails if the new test leaves an unused value or the helper is misformatted (mutation-prose: static lint row with no runtime behavior to mutate) | CLI-executable | post-impl | `cd engine && go vet ./internal/sim && test -z "$(gofmt -l internal/sim)"` |
| 8 | The recorder exits 0 and writes the evidence file for `TestTracePinnedPl0025ScaledDraw` against `bucketweights.go`; fails if the pinned test executes no added line of the ported file, as when the floor branch and test stop calling `scaledDraw` (mutation-prose: one-time evidence write that the pre-fire check re-verifies) (one-time-check: evidence record) | CLI-executable | post-impl | `cd tools/postplan-harness && python3 -m harness.trace_pinned record --branch jsb-port-pl-0025 --test ./internal/sim:TestTracePinnedPl0025ScaledDraw --capture pl-0025.jsonl --capture-host jsb-native --ported engine/internal/sim/bucketweights.go` |
| 9 | The new test file carries no routine name or hex address, and the rewritten floor line carries no routine name; ran both greps once and saw no match (mutation-prose: name hygiene of comments with no executed code) (one-time-check: name-hygiene grep) | CLI-executable | post-impl | `! grep -nE -e 'FUN_' -e '0x[0-9a-fA-F]{6}' engine/internal/sim/tracepinned_pl0025_test.go && ! grep -nE 'scaledDraw\(r\.Float64\(\), andOneBucketFloor\).*FUN_' engine/internal/sim/bucketweights.go` |

All verification is automated — no manual testing needed. <!-- slop-ok -->

## Executable Mutations

```mutation
row: 2
file: engine/internal/sim/bucketweights.go
match: return scaledDraw(r.Float64(), andOneBucketFloor)
replace: return scaledDraw(r.Float64(), d90MakeShareQuarter)
check: cd engine && go test -count=1 -run '^TestBucket3WeightFloorUsesScaledDraw$' ./internal/sim
```

```mutation
row: 3
file: engine/internal/sim/bucketweights.go
match: return scaledDraw(r.Float64(), andOneBucketFloor)
replace: return scaledDraw(r.Float64()*r.Float64(), andOneBucketFloor)
check: cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0025ScaledDraw$' ./internal/sim
```

Rows 4 through 9 carry `(mutation-prose: ...)` in their cells. Row 1 is pre-impl and needs no block.

## Out of Scope

- Every other parity row; this PR ports pl-0025 only.
- Recapturing this routine with its float return value and asserting the returned double (the follow-up named in Approach).
- Switching the engine draw to `Raw()/32768` or any other scale formula.
- Rewriting the other address-bearing comments already in `engine/internal/sim/bucketweights.go`; only the floor-branch line is touched.
- Any edit to jsb-native, `cleanroom/`, or `ibl-engine`, and any added or edited capture file.
- Retuning `andOneBucketFloor` or any other fitted constant.

## Automouse Hold Justification

**Category:** reducible-confirmed — `hold_trigger: trace-pinned`, named alone by the caller's hard constraint; `harness.trace_pinned check` is the mechanical check that clears it.

**Decision:** Merge once the trace-pinned evidence check reports ok; that check clears this hold with no reviewer.

**Discharged by matrix rows:** 3, 4, 8, plus the Phase 3 pre-fire `harness.trace_pinned check` step.

The check is already built: it re-runs the pinned test against the recorded evidence and confirms the test executes an added line of the ported file, so no human judgment remains.
