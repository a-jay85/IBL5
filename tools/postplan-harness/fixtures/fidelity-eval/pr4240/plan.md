---
impl_model: opus
auto_merge: false
hold_trigger: trace-pinned
---
# Port the ball-handler selector (parity row pl-0010) into the Go engine, pinned by trace test


Shared context: `~/claude-plans/jsb-port-pl-0010-shared-context.md` (pointers and resolved decisions; not restated here).

## Phase 1: Map capture fields to engine inputs and pin the current pick

**Tier:** self

**No diff:** this phase only runs the reference tools and the baseline tests, and writes no file.

1. Run the baseline on the untouched tree and keep the output for the PR body (matrix row 1):
   ```bash
   cd engine && go test -count=1 ./internal/sim/
   ```
   Every test must pass. This pins the current `selectBallHandler` pick (`ballhandler_test.go`) and the engine goldens (`golden_test.go`) before any edit.
2. Read the routine's behavior summary and its struct-field reads with `bin/jsb-ref 004e04e0` (no `0x` prefix; the prefixed form returns "no match") and `bin/jsb-verdict` for row pl-0010. Do not open the master reference or decompiled C in full. Keep everything you learn out of IBL5 files except the Go logic itself.
3. Print the capture shape facts the port needs (matrix row 2). This reads counts only and copies no capture value into the repo:
   ```bash
   python3 -I -c 'import json,sys,collections as C
   f=open(sys.argv[1]); next(f); n=0; fl=C.Counter(); integral=C.defaultdict(lambda: True)
   for line in f:
       r=json.loads(line); n+=1; fl[len(r["out"]["flags6334"])]+=1
       for p in r["in"]["players"]:
           for k,v in p.items(): integral["players."+k] &= float(v).is_integer()
       for k,v in r["in"]["team"].items(): integral["team."+k] &= float(v).is_integer()
       for k,v in r["in"]["coach"].items(): integral["coach."+k] &= float(v).is_integer()
   print("records",n); print("flags6334 lengths",dict(fl))
   print("non-integral fields",sorted(k for k,v in integral.items() if not v))' \
     /Users/ajaynicolas/GitHub/IBL5/jsb-native/captures/pl-0010.jsonl
   ```
   Expect `records 1496` and one flags length. Paste that length as the value of `ballHandlerFlagCount` in Phase 3. A field listed as non-integral decodes to `float64`; every other field decodes to `int`.
4. Fill this field map in your working notes from step 2. It becomes the doc comment on `ballHandlerInputs` in Phase 3:

   | Capture `in` key | Routine reads it? | Engine source today |
   |---|---|---|
   | `players[].d90` | yes (usage-dominance numerator) | `twoPtBucketWeight` composite (`usagedominance.go`) |
   | `players[].idx`, slot order | yes | `onCourt.slot`, `teamState.players` order |
   | `prev_handler`, `p8_in`, `play_type`, `off_team`, `home_court` | per jsb-ref | none confirmed |
   | `players[].oo/do_/po/i54c/d78/d98/da0/da8/db0/de0` | per jsb-ref | none confirmed |
   | `team.*`, `coach.*`, `pos_base`, `hca`, `flags`, `e16ea8`, `args` | per jsb-ref | none confirmed |

**Stop-and-record path.** If jsb-ref shows the routine reads a field that the capture `in` object does not carry, stop. Do not guess a value, and do not fire post-plan. Leave the worktree dirty and end with a prose handoff that names the missing field and the jsb-ref line that reads it. The same stop applies in Phase 3 when records still mismatch after the port follows jsb-ref exactly. A fitted engine constant is never the fix.

## Phase 2: Add the red trace-pinned test TestTracePinnedPl0010BallHandler

**Tier:** self

Create `engine/internal/sim/tracepinned_pl0010_test.go` (package `sim`), copying the shape of `engine/internal/sim/tracepinned_pl0027_test.go` (the `SkipIfAbsent`, `MustLoad`, record loop and `json.Unmarshal` block near its line 40).

**Reuse:** `jsbtrace.SkipIfAbsent` and `jsbtrace.MustLoad` (`engine/internal/jsbtrace/jsbtrace.go:187`, `:203`), `rng.NewReplay` and its `Draws()` (`engine/internal/rng/replay.go:40`, `:52`), the `*rng.ExhaustedError` panic type. Give the `Rand` decode field the same Go type that the pl0027 test uses.

Contents:

- `pl0010In` and `pl0010Out` decode structs. Their JSON tags are the capture keys (`prev_handler`, `players`, `do_`, `flags6334` and the rest). Field types follow Phase 1 step 3. The capture keys live only in this test file.
- `func pl0010Inputs(in pl0010In) ballHandlerInputs` converts one decoded record into the production input struct. It is the only place a capture key meets a production field name.
- `TestTracePinnedPl0010BallHandler(t *testing.T)`:
  ```go
  const name = "pl-0010.jsonl"
  jsbtrace.SkipIfAbsent(t, name)
  c := jsbtrace.MustLoad(t, name)
  for i, rec := range c.Records {
      // unmarshal rec.In into pl0010In and rec.Out into pl0010Out
      rp := rng.NewReplay(in.Rand)
      got := selectBallHandlerJSB(pl0010Inputs(in), rp)
      // t.Errorf with the record index i and in.PlayType on any mismatch of
      // got.Ret, got.Slot, got.P6, got.P8, got.Flags against the decoded out
      // t.Errorf when rp.Draws() != len(in.Rand)
  }
  ```
  Wrap each record in `t.Run(fmt.Sprintf("rec%04d_play%d", i, in.PlayType), ...)` so the 7 `play_type` 6 records report on their own (matrix row 5). Never skip or filter a record.
- `TestTracePinnedPl0010BallHandlerShortStream(t *testing.T)`: same skip and load calls. For every record, replay `in.Rand[:len(in.Rand)-1]` and assert that `selectBallHandlerJSB` panics with `*rng.ExhaustedError` (use `defer`/`recover` plus `errors.As`). A record whose stream already ran out at the last draw proves the routine consumes every captured draw (matrix row 7).

Add a compile stub to `engine/internal/sim/ballhandler.go` so the test builds: the types of Phase 3 and `selectBallHandlerJSB` returning `ballHandlerResult{}`. Run matrix row 3 and see it red before Phase 3 starts.

## Phase 3: Port the ball-handler pick into a pure helper with explicit inputs

**Tier:** self

Edit `engine/internal/sim/ballhandler.go`. Anchor: the new code goes after the closing brace of the function that opens with

```go
func selectBallHandler(t *teamState, r *rng.RNG) onCourt {
```

Leave `selectBallHandler` itself byte-identical (see Phase 5).

Add:

```go
// ballHandlerFlagCount is the per-slot flag count the routine writes (Phase 1 step 3).
const ballHandlerFlagCount = <N from Phase 1>

type ballHandlerPlayer struct { /* one field per per-player input, Phase 1 map */ }

// ballHandlerInputs holds every value the ported ball-handler selector reads.
type ballHandlerInputs struct {
    Players [5]ballHandlerPlayer
    // team, coach and possession-context fields, Phase 1 map
}

type ballHandlerResult struct {
    Ret   int
    Slot  int
    P6    int
    P8    int
    Flags [ballHandlerFlagCount]int
}

func selectBallHandlerJSB(in ballHandlerInputs, r *rng.RNG) ballHandlerResult {
    // ported pick arithmetic, in jsb-ref draw order
    flags := usageDominanceFlagsFor(in)
    return ballHandlerResult{
        Ret:   ret,
        Slot:  slot,
        P6:    p6,
        P8:    p8,
        Flags: flags,
    }
}
```

Rules for the body:

- Name each field after the meaning jsb-ref gives it. A field jsb-ref leaves unnamed gets a neutral name (`aux1`, `aux2`, ...) and a doc line saying the reference gives no meaning. No field name, comment or constant carries a hex offset, a `FUN_` token or decompiled text.
- Draw from `r` in the order jsb-ref lists the calls. Use the `rng` methods that the pl0027 and pl0028 ports use for the reference's double draw and its integer draw. Read raw values with `r.Raw()` (`engine/internal/rng/rng.go:47`) only where those ports do.
- The local names `ret`, `slot`, `p6`, `p8` and `flags` and the gofmt-aligned return literal above are fixed. The executable mutations match them.
- `usageDominanceFlagsFor` comes from Phase 4. Until then it returns a zero array, so the flag comparison stays red and the other four outputs go green.

Run the package and the trace test with the capture directory set:

```bash
cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures \
  go test -count=1 -run '^TestTracePinnedPl0010BallHandler' ./internal/sim/
```

If a drawsite coverage test in the sim package fails and names `selectBallHandlerJSB`, add `"sim.selectBallHandlerJSB": "",` to `engine/internal/sim/drawsites.go` next to the existing line that opens `"sim.selectBallHandler":`. The empty mapping copies the existing entry, and the doc comment carries no `FUN_` token (Design decisions D4).

**Negative check:** insert `_ = r.Raw()` at the top of `selectBallHandlerJSB`, see rows 4, 6 and 7 go red, then restore it.

## Phase 4: Fold the usage-dominance flag outputs into the ported routine

**Tier:** self

**Reuse:** `computeUsageDominanceFlags` (`engine/internal/sim/usagedominance.go:23`). PR 1541 already pinned its numerator, the `d90` composite that `twoPtBucketWeight` computes. Do not port the flag logic a second time.

Add `usageDominanceFlagsFor(in ballHandlerInputs) [ballHandlerFlagCount]int` to `engine/internal/sim/ballhandler.go`, directly below `selectBallHandlerJSB`. Pick its body by the parameter type of `computeUsageDominanceFlags`. The rule is mechanical:

- **Its parameters are per-slot values** (weights, composites or a slice of them). Build them from `in.Players[k]` and call it directly. `usagedominance.go` stays unchanged.
- **It takes `*teamState` or `onCourt` values.** A capture record cannot build those without inventing ratings. Split the arithmetic into `usageDominanceFlagsFromWeights` in `engine/internal/sim/usagedominance.go`, taking the per-slot composites. Make `computeUsageDominanceFlags` compute its composites the way it does today and then call the new function. Call the new function from `usageDominanceFlagsFor`. The split moves code without changing it, so existing usage-dominance tests and goldens stay byte-identical (matrix row 9).

Copy the result into the fixed-length array slot for slot, in the index order the capture's `flags6334` uses (slot 1 at index 0 unless jsb-ref says otherwise). If `flags6334` holds more entries than the five slots, fill the rest from jsb-ref's description of the routine's writes. If jsb-ref names no source for an entry, take the stop-and-record path of Phase 1.

Run matrix rows 4 to 9. All must pass.

**Correction to the Phase 3 negative check:** an extra `r.Raw()` at entry drains the short stream even sooner, so row 7 stays green under that mutation. Rows 4 and 6 go red. Row 7 goes red only when the port drops its last draw (the row-7 mutation prose).

## Phase 5: Rewire the selectBallHandler callers and refresh engine goldens

**Tier:** self

**No diff:** this phase verifies that callers and goldens stay untouched, and edits no file.

This PR does not rewire `possession.go:205` or `transition.go:118`, and no golden moves (Design decisions D3). `selectBallHandler(t *teamState, r *rng.RNG) onCourt` keeps its signature and body, so both callers compile unchanged.

1. Run matrix row 10: the whole engine module passes, `golden_test.go` included, with no regenerated golden file.
2. Run matrix row 11: the diff against `master` is empty for both caller files and for the existing body of `selectBallHandler`.
3. Run `cd engine && go vet ./internal/sim/` and `cd engine && gofmt -l internal/sim`. The second must print nothing.

If row 10 fails on a golden, a Phase 3 or 4 edit leaked into the production path. Find it and revert it. Never regenerate a golden in this PR.

## Phase 6: Record trace-pinned evidence and replay progress

**Tier:** self

1. Run matrix row 12 with the capture directory set. Expect exactly one top-level `--- PASS: TestTracePinnedPl0010BallHandler` line:
   ```bash
   cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures \
     go test -count=1 -v -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/ \
     | grep -c -- '^--- PASS: TestTracePinnedPl0010BallHandler '
   ```
   It prints `1`.
2. Confirm the `--test` token form with `cd tools/postplan-harness && python3 -m harness.trace_pinned record --help`. Then record the evidence (matrix row 13). The `--ported` list holds every changed non-test `.go` file: `engine/internal/sim/ballhandler.go` always, plus `engine/internal/sim/usagedominance.go` when Phase 4 split it, plus `engine/internal/sim/drawsites.go` when Phase 3 extended it.
   ```bash
   cd tools/postplan-harness && \
     JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures \
     python3 -m harness.trace_pinned record \
       --branch jsb-port-pl-0010 \
       --test internal/sim:TestTracePinnedPl0010BallHandler \
       --capture pl-0010.jsonl \
       --capture-host jsb-native \
       --ported engine/internal/sim/ballhandler.go
   ```
   Keep the evidence file the recorder writes in the tree. Do not hand-edit it.
3. Replay progress (`engine/docs/jsb-trace-capture.md` § Replay progress for port branches): production code is unchanged, so head replays the same as base and the hold may stay with `replay-no-progress`. That outcome is expected and recorded in the Automouse Hold Justification below. The recorder output is the evidence the `trace-pinned` token names.
4. Last pre-fire step, after every other check:
   ```bash
   cd tools/postplan-harness && python3 -m harness.trace_pinned check --branch jsb-port-pl-0010
   ```
   A non-zero exit means do not fire.

## Approach

The port adds one pure function, `selectBallHandlerJSB(in ballHandlerInputs, r *rng.RNG) ballHandlerResult`, to `engine/internal/sim/ballhandler.go`. It takes every value the routine reads as an explicit input and returns all five captured outputs. `TestTracePinnedPl0010BallHandler` feeds it each of the 1496 capture records with `in.rand` replayed through `rng.NewReplay`, and requires exact equality on every output and on the draw count. The flag outputs reuse `computeUsageDominanceFlags`. Production `selectBallHandler` and its two callers stay unchanged in this PR, so no engine golden moves. The engine has a confirmed source for only one captured input group: the `d90` composite through `twoPtBucketWeight`. Wiring production now would mean inventing values for the rest. I rejected rewiring `selectBallHandler` through an adapter for that reason: the adapter would guess inputs, move every downstream golden, and risk losing replay progress over base. The plan carries hold token `trace-pinned`, fixed by the request. The trace-pinned evidence and the `harness.trace_pinned check` pre-fire step back it. The implementation model is `opus` for gate-13 reason (1): Phase 3 ports the routine's arithmetic from the `bin/jsb-ref` summary, so its design is not fully resolved at plan time. The request's stop-and-record rule for a missing capture field also needs judgment in flight.

**Recorded fork (hold).** An unwired port gives no replay progress over base, because the whole-day replay runs the production path and production is unchanged. The `trace-pinned` token needs that progress for a `jsb-port-*` branch, so the hold may stay with `replay-no-progress`. I kept the hold token the request fixed and wrote the justification below. The alternative, rewiring production through guessed inputs, is rejected in Architectural trade-offs.

## Design decisions

- **D1, port target (self-resolved).** The routine is the ball-handler selector (`bin/jsb-ref 004e04e0` names it `select_ball_handler`). The engine's counterparts are `selectBallHandler` (`ballhandler.go:43`) for the pick and `computeUsageDominanceFlags` (`usagedominance.go:23`) for the per-slot flags. `matchupQuality` (`matchup.go:14`) ports a different routine and stays untouched, although the parity row lists `matchup.go`.
- **D2, field mapping (self-resolved, with stop-and-record).** Each input the routine reads becomes a field of `ballHandlerInputs`. Only the test's `pl0010Inputs` fills it from capture keys. Phase 1 step 4 records which fields have an engine source today. If jsb-ref shows a read that the capture `in` object lacks, the run stops and records the field (Phase 1). It never guesses a value.
- **D3, Go signature (self-resolved).** `selectBallHandler(t *teamState, r *rng.RNG) onCourt` keeps its signature and body. `possession.go:205` and `transition.go:118` compile unchanged, and no golden moves. The outputs map to `ballHandlerResult`: `ret` to `Ret` (the player index the routine returns), `slot` to `Slot`, the `p6`/`p8` out-parameters to `P6`/`P8` (`p8_in` is the input side of `P8`), and `flags6334` to `Flags`. A later unit adds engine-state sources for the unmapped inputs and then routes `selectBallHandler` through the helper, picking the `onCourt` whose `slot` equals `Slot`.
- **D4, drawsite mapping (self-resolved).** No new comment carries a `FUN_` token or an address, which honors the no-address constraint even though `usagedominance.go:3` and `matchup.go:3` already carry such tokens. `selectBallHandler` stays mapped to `""` in `drawsites.go`. The new helper gets a `""` entry only when a coverage test demands it (Phase 3). The `jsbreplay` divergence finder therefore cannot attribute draws to this routine. That costs nothing now, because the helper is off the production draw path.
- **D5, capture keys in the test (self-resolved).** The decode structs' JSON tags name capture keys, as the pl0027 and pl0028 tests do. They are schema names. No capture value, address or decompiled text enters any IBL5 file.
- **R1, residual: `flags6334` length and field numeric types.** The Phase 1 step 3 run settles both before any code is written.
- **R2, residual: `computeUsageDominanceFlags` parameter type.** Phase 4 gives a mechanical rule for each shape.
- **R3, residual: `--test` token form for the recorder.** Phase 6 step 2 reads `--help` first. The contract's form is `<package>:<Test>`.
- **R4, residual: whether `golangci-lint` flags the test-only helper as unused.** If the `Engine` lint job reports `unused` on `selectBallHandlerJSB` or its types, add `//nolint:unused // pinned by TestTracePinnedPl0010BallHandler; production wiring is a later unit` on each flagged declaration.

## Must preserve

- `engine/internal/sim/ballhandler.go`: `selectBallHandler` keeps its signature, its single `r.Float64()` draw and its body byte-identical (matrix rows 10 and 11).
- `engine/internal/sim/usagedominance.go`: `computeUsageDominanceFlags` returns the same flags for the same team state. A Phase 4 split moves its arithmetic and keeps every early return and guard it has today (matrix row 9).
- `engine/internal/sim/tracepinned_pl0010_test.go`: `jsbtrace.SkipIfAbsent` runs before `jsbtrace.MustLoad` in both tests, so CI without the capture skips cleanly.
- `engine/internal/rng/replay.go`: the `*rng.ExhaustedError` panic on an empty stream stays uncaught inside `selectBallHandlerJSB`. Only the short-stream test recovers it.

## Critical Files

- `engine/internal/sim/ballhandler.go` (edit: add `ballHandlerInputs`, `ballHandlerResult`, `selectBallHandlerJSB`, `usageDominanceFlagsFor`)
- `engine/internal/sim/tracepinned_pl0010_test.go` (Create: the two trace-pinned tests and the capture decoder)
- `engine/internal/sim/usagedominance.go` (conditional — split only when `computeUsageDominanceFlags` takes team state, Phase 4)
- `engine/internal/sim/drawsites.go` (conditional — entry added only when a drawsite coverage test names the helper, Phase 3)
- `engine/internal/sim/ballhandler_test.go` (unchanged)
- `engine/internal/sim/golden_test.go` (unchanged)
- `engine/internal/sim/possession.go` (unchanged)
- `engine/internal/sim/transition.go` (unchanged)
- `engine/internal/sim/tracepinned_pl0027_test.go` (template)
- `engine/internal/jsbtrace/jsbtrace.go` (reference)
- `engine/internal/rng/replay.go` (reference)
- `engine/docs/jsb-trace-capture.md` (reference)

## Architectural trade-offs

- **Unwired pure helper (chosen) against rewiring `selectBallHandler` now.** The pure helper lets the capture pin the full routine, all 1496 records and every draw, without inventing engine values for inputs that have no source yet. Rewiring would change the draw count on every possession, move all engine goldens, and depend on guessed inputs that could lose replay progress over base. The cost of the chosen design is that the parity program gains a pinned port with no simulation effect until a later unit maps the inputs.
- **Reuse `computeUsageDominanceFlags` (chosen) against porting the flags inside the new helper.** PR 1541 already pinned that arithmetic. A second copy would drift from it, and a single owner keeps the flags consistent between the production path and the pinned port.
- **Fixed-length `Flags` array (chosen) against a slice.** The length comes from one run of the capture (Phase 1), so the compiler rejects a wrong-length result and the equality check compares whole values.

## Verification Matrix

All verification is automated.

| # | What to verify | Test type | Timing | Location |
|---|---|---|---|---|
| 1 | Phase 1 baseline: the sim package passes on the untouched tree, pinning the current `selectBallHandler` pick and the goldens. A flipped comparison in the `selectBallHandler` weighted roll would fail it. | CLI-executable | pre-impl | `cd engine && go test -count=1 ./internal/sim/` |
| 2 | Phase 1 capture shape: the read prints `records 1496`, one `flags6334` length and the non-integral field list that sets `ballHandlerFlagCount` and the decode types. (one-time-check: one command's printed output) | CLI-executable | pre-impl | `python3 -I -c "import json,collections as C;f=open('/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures/pl-0010.jsonl');next(f);r=[json.loads(l) for l in f];print(len(r),dict(C.Counter(len(x['out']['flags6334']) for x in r)))"` |
| 3 | Phase 2 red run: `TestTracePinnedPl0010BallHandler` fails against the zero-result stub. (one-time-check: counterfactual red run before the port) | CLI-executable | pre-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/` |
| 4 | Phase 3: for every record, `Ret`, `Slot`, `P6` and `P8` equal `out.ret`, `out.slot`, `out.p6` and `out.p8`. Setting `P8` from `p6` in the result literal fails it. | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/` |
| 5 | Phase 3 boundary: the 7 `play_type` 6 subtests (`_play6`) all pass. Returning `slot + 1` as `Slot` fails them. | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -v -run '^TestTracePinnedPl0010BallHandler$/_play6$' ./internal/sim/` |
| 6 | Phase 3 boundary: `rp.Draws()` equals `len(in.Rand)` for the 1-, 2- and 3-draw records. An extra `r.Raw()` at the top of `selectBallHandlerJSB` fails it. | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/` |
| 7 | Phase 3 negative: with the last draw removed from each record's stream, `selectBallHandlerJSB` panics with `*rng.ExhaustedError` for every record. A port that skips its final draw fails it. (mutation-prose: the final draw site is authored from jsb-ref in Phase 3, so no fixed match text exists) | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandlerShortStream$' ./internal/sim/` |
| 8 | Phase 4: `Flags` equals `out.flags6334` for every record. Passing zero inputs to `usageDominanceFlagsFor` fails it. | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/` |
| 9 | Phase 4: the existing usage-dominance tests and the PR 1541 trace pin still pass with the capture directory set. A split that changes a flag value of 4 to 0 fails them. (mutation-prose: the split's code shape depends on the R2 outcome, so no fixed match text exists) | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 ./internal/sim/` |
| 10 | Phase 5: the whole engine module passes with every golden unchanged. Routing `selectBallHandler` through `selectBallHandlerJSB` would move the goldens and fail `golden_test.go`. (mutation-prose: the module run exceeds the per-check time floor) | CLI-executable | post-impl | `cd engine && go test -count=1 ./...` |
| 11 | Phase 5: `git diff --exit-code master -- engine/internal/sim/possession.go engine/internal/sim/transition.go` exits 0, and `git diff master -- engine/internal/sim/ballhandler.go` shows only added lines. An edit to either caller fails it. (one-time-check: one command's printed output) | CLI-executable | post-impl | repo root, the two `git diff` commands |
| 12 | Phase 6: the trace-pinned run prints exactly one `--- PASS: TestTracePinnedPl0010BallHandler` line. Setting `P8` from `p6` fails it. | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -v -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/ \| grep -c -- '^--- PASS: TestTracePinnedPl0010BallHandler '` |
| 13 | Phase 6: `harness.trace_pinned record` writes the evidence for `jsb-port-pl-0010` naming the test, `pl-0010.jsonl`, host `jsb-native` and the ported files. (one-time-check: evidence record) | CLI-executable | post-impl | `cd tools/postplan-harness && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures python3 -m harness.trace_pinned record --branch jsb-port-pl-0010 --test internal/sim:TestTracePinnedPl0010BallHandler --capture pl-0010.jsonl --capture-host jsb-native --ported engine/internal/sim/ballhandler.go` |

## Executable Mutations

```mutation
row: 4
file: engine/internal/sim/ballhandler.go
match: P8:    p8,
replace: P8:    p6,
check: cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/
```

```mutation
row: 5
file: engine/internal/sim/ballhandler.go
match: Slot:  slot,
replace: Slot:  slot + 1,
check: cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$/_play6$' ./internal/sim/
```

```mutation
row: 6
file: engine/internal/sim/ballhandler.go
match: func selectBallHandlerJSB(in ballHandlerInputs, r *rng.RNG) ballHandlerResult {
replace: func selectBallHandlerJSB(in ballHandlerInputs, r *rng.RNG) ballHandlerResult { _ = r.Raw()
check: cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/
```

```mutation
row: 8
file: engine/internal/sim/ballhandler.go
match: flags := usageDominanceFlagsFor(in, r)
replace: flags := usageDominanceFlagsFor(ballHandlerInputs{}, r)
check: cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/
```

```mutation
row: 12
file: engine/internal/sim/ballhandler.go
match: P8:    p8,
replace: P8:    p6,
check: cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -v -run '^TestTracePinnedPl0010BallHandler$' ./internal/sim/
```

Rows 7, 9 and 10 carry `mutation-prose` reasons in their cells. Rows 11 and 13 are one-time checks with no production mutation.

## Automouse Hold Justification

Hold token `trace-pinned` (gate 14(f) shape, fixed by the request's hard constraint). The test, the evidence record and `harness.trace_pinned check` are all machine-checked, so no human judgment is needed on correctness. The merge waits on the replay-progress check alone: this PR leaves production `selectBallHandler` unwired, so head and base replay identically and the harness may report `replay-no-progress`. The fork is wiring production now (guessed inputs, moved goldens) against pinning now and wiring in a later unit. I chose pinning now. If the harness lifts the hold, the PR merges without an owner. If it keeps it, the owner merges a PR whose test already passes.

## Out of Scope

- Rewiring `selectBallHandler`, `possession.go` or `transition.go` to the ported helper, and any golden regeneration. A later unit does this once engine state supplies the unmapped inputs.
- Adding engine-state sources (bundle or `onCourt` fields) for the captured inputs that have none today.
- Mapping `selectBallHandler` or the new helper to a `FUN_` token in `drawsites.go`.
- `matchupQuality` in `engine/internal/sim/matchup.go` and every other parity row.
- Any edit to `jsb-native`, `cleanroom/` or the `ibl-engine` repo, and any change to the capture file.
- Retuning a fitted engine constant.

## Principles applied

- Smallest change that works: the port ships as a pure helper with production `selectBallHandler` and both callers unchanged, so no golden moves and no input value is guessed (Phase 5).
- Subtract before you add: the flag outputs call the existing `computeUsageDominanceFlags`, or a function split out of it, and are not ported a second time (Phase 4).
- Name the data shape first: `ballHandlerInputs` and `ballHandlerResult` own the routine's inputs and outputs, and only the test's `pl0010Inputs` knows the capture keys (Phases 2 and 3).
- Prove it on the real artifact: the pinned test runs against the real capture file with `JSB_TRACE_CAPTURE_DIR` set, and the evidence is recorded from that run (Phase 6).
