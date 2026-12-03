---
impl_model: sonnet
auto_merge: false
hold_trigger: unresolved-fork
---
# Plan: Pin the pl-0027 (FUN_004e4e90) draw contract and record the capture-field limit


## Phase 1: Add the pl-0027 capture-limit test with synthetic negative cases

**Tier:** Sonnet (inline — one new test file written from the literal recipe below, well below the ~15K bar)

Create `engine/internal/sim/capturelimit_pl0027_test.go` — NEW. This file is the machine-checked form of the stop rule. It holds no port. It fails loudly when a recapture adds record field keys, which is the signal that pl-0027 is ready for a real trace-pinned port.

**Reuse:** `jsbtrace.SkipIfAbsent` and `jsbtrace.MustLoad` from `engine/internal/jsbtrace/jsbtrace.go`, called in the same order as `TestTracePinnedPl0025ScaledDraw` in `engine/internal/sim/tracepinned_pl0025_test.go`. Decode `rec.In` / `rec.Out` the way that test does (`json.Unmarshal(rec.In, ...)`).

Write the file with exactly this content:

```go
package sim

import (
	"encoding/json"
	"sort"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// The pl-0027 capture carries only these keys today. Its records hold no
// record field values on entry or exit, so no Go port can be pinned against
// it yet (engine/docs/jsb-trace-capture.md, "Rows blocked on a richer
// capture"). When a recapture adds field keys, the live test below fails and
// the row is ready for a trace-pinned port that replaces this file.
var (
	pl0027InKeys  = []string{"args", "rand"}
	pl0027OutKeys = []string{"ret"}
)

// extraCaptureKeys decodes raw as one JSON object and returns its keys that
// are absent from allowed, sorted. It returns an error when raw is not an
// object.
func extraCaptureKeys(raw []byte, allowed []string) ([]string, error) {
	var m map[string]json.RawMessage
	if err := json.Unmarshal(raw, &m); err != nil {
		return nil, err
	}
	ok := make(map[string]bool, len(allowed))
	for _, k := range allowed {
		ok[k] = true
	}
	var extra []string
	for k := range m {
		if !ok[k] {
			extra = append(extra, k)
		}
	}
	sort.Strings(extra)
	return extra, nil
}

// TestCaptureLimitPl0027KeyCheck runs extraCaptureKeys on synthetic records,
// so the key check itself is held without the private capture.
func TestCaptureLimitPl0027KeyCheck(t *testing.T) {
	cases := []struct {
		name    string
		raw     string
		want    string
		wantErr bool
	}{
		{"allowed keys only", `{"args":[1],"rand":[2]}`, "", false},
		{"one field input", `{"args":[1],"rand":[2],"rating":7}`, "rating", false},
		{"two field inputs sorted", `{"z":1,"args":[],"a":2}`, "a,z", false},
		{"empty object", `{}`, "", false},
		{"not an object", `[1,2]`, "", true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := extraCaptureKeys([]byte(tc.raw), pl0027InKeys)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("want a decode error, got keys %v", got)
				}
				return
			}
			if err != nil {
				t.Fatalf("decode: %v", err)
			}
			if s := strings.Join(got, ","); s != tc.want {
				t.Fatalf("extra keys = %q, want %q", s, tc.want)
			}
		})
	}
}

// TestCaptureLimitPl0027NoFieldInputs checks that the pl-0027 capture still
// carries no record field values. A failure means the capture was enriched:
// port the routine with a trace-pinned test and delete this file.
func TestCaptureLimitPl0027NoFieldInputs(t *testing.T) {
	jsbtrace.SkipIfAbsent(t, "pl-0027.jsonl")
	c := jsbtrace.MustLoad(t, "pl-0027.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		var draws struct {
			Rand []int `json:"rand"`
		}
		if err := json.Unmarshal(rec.In, &draws); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if len(draws.Rand) == 0 {
			t.Fatalf("record %d: in carries no rand draws", i)
		}
		extraIn, err := extraCaptureKeys(rec.In, pl0027InKeys)
		if err != nil {
			t.Fatalf("record %d: decode in keys: %v", i, err)
		}
		extraOut, err := extraCaptureKeys(rec.Out, pl0027OutKeys)
		if err != nil {
			t.Fatalf("record %d: decode out keys: %v", i, err)
		}
		if len(extraIn) > 0 || len(extraOut) > 0 {
			t.Fatalf("record %d: capture now carries field keys (in %v, out %v); pl-0027 is unblocked for a trace-pinned port", i, extraIn, extraOut)
		}
	}
}
```

Constraints the implementer keeps:
- Never hard-code the capture's draw count, argument count, or record count. The test checks key names and a non-empty `rand` only.
- No jumpshot address, decompiled text, or capture value goes in the file. The only literals are the key names `args`, `rand`, `ret` and the capture file name.
- If `rec.In` is a named type that `json.Unmarshal` accepts but the `[]byte` parameter does not, convert at the call site with `[]byte(rec.In)`. Change nothing else.

**Post-impl check (matrix rows 1, 2):** `cd engine && go test -count=1 -v -run '^TestCaptureLimitPl0027KeyCheck$' ./internal/sim/` prints five subtest `--- PASS` lines and a final `ok`.

**Negative check (loop in `extraCaptureKeys`, rows 1 and 2):** replace `return extra, nil` with `return nil, nil`, rerun the command above, and see the `one field input` and `two field inputs sorted` subtests fail. Restore it. Then replace `return nil, err` with `return nil, nil`, rerun, see `not an object` fail, and restore it.

**Post-impl check (rows 3, 4):** run the live test with `JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures` set (expect `--- PASS`) and with the variable unset (expect `--- SKIP`). Commands are in the Verification Matrix.

## Phase 2: Record the pl-0027 stop in engine/docs/jsb-trace-capture.md

**Tier:** Haiku (inline — appends one literal doc section to one existing file)

**Anchor:** the end of `engine/docs/jsb-trace-capture.md`; the new section goes after its final line and no existing line moves.

Modify `engine/docs/jsb-trace-capture.md`. Read its last 15 lines first, then append the section below after the file's final line, separated by one blank line. Do not edit any existing line, with one exception: if the file's frontmatter has a `last_verified:` line, set it to the output of `date +%F`.

Append exactly:

```markdown
## Rows blocked on a richer capture

A capture can be too thin to pin a port. Some records hold only the call's raw `args` and its `rand` draws in `in`, and only `ret` in `out`. Those records carry none of the record values the routine reads or writes. No Go port can be checked against such a capture, so the row stays at `captured` and gets no trace-pinned evidence.

- **pl-0027.** The routine updates a set of league records once per sim day, and each pass scales a draw by a record value. The capture carries none of those record values, and its `out` carries no updated values. The Go engine also has no sim-day record loop to host a port: every draw site in `engine/internal/sim/` runs inside a game. `TestCaptureLimitPl0027NoFieldInputs` in `engine/internal/sim/capturelimit_pl0027_test.go` fails when a recapture adds field keys, which marks the row ready for a real port. The fix belongs on the jsb-native side: recapture with the record values read on entry and written on exit.
```

The section names the parity row id only. It carries no function address, no capture value, and no decompiled text.

**Post-impl check (rows 7, 8, 9):** the section heading and the test name are present, the new lines carry no address, and `bin/check-prose --since=master` plus `bin/check-docs --since=master --no-staleness` exit 0.

## Phase 3: Run the package test (capture dir set and unset), lint, prose and doc gates

**Tier:** Haiku (inline — runs the listed commands and reports their output; any failure goes back to the run model to interpret)

**No diff:** this phase only runs the verification commands and reports their output.

Run, from the worktree root, every post-impl command in the Verification Matrix in row order: rows 1 to 10. On any non-zero exit, stop and hand the output to the run model. Never edit the capture or loosen the key sets to make the live test pass. A failing row 3 means the capture now carries field keys. In that case the honest next step is a real port in a new plan, and this PR does not ship.

This plan carries no trace-pinned evidence step and no pre-fire `python3 -m harness.trace_pinned check`. No ported `.go` file exists for `--ported` to name (see Approach).
## Approach

Shared context: `/Users/ajaynicolas/claude-plans/jsb-port-pl-0027-shared-context.md`.

**Decision: option B (stop and record).** The plan ships no Go port of FUN_004e4e90. It ships a capture-limit test and a doc note. Evidence gathered at plan time:

- The capture cannot pin the routine's math. Each record's `in` holds only six pointer-like `args` and the `rand` draws, and each `out` is only `ret`. The routine scales each draw by a record value and can add draws when two record flags are set. Neither the values nor the flags appear in the capture, and no updated record value appears in `out`.
- The Go engine has no host for the routine. A grep of the RNG draw sites (`Float64()`, `Intn(`) in the non-test files of `engine/internal/sim/` hits only in-game files: `ballhandler.go`, `block.go`, `bucketweights.go`, `injury.go`, `outcome.go`, `possession.go`, `rebound.go`, `shotselect.go`, `steal.go`, `teamfoul.go`, `tempo.go`, `threeptfoul.go`, `transition.go`. `Simulate` in `engine/internal/sim/sim.go` loops only over `b.Schedule`. `energy.go` makes no draws. No sim-day, per-record update loop exists to port into.

**Rejected: option A.** Option A writes a new Go loop that calls `scaledDraw` once per pass and has a test assert that it consumes the replayed draws. That loop would have no production caller, and its per-pass scale and flag inputs would be invented, which is the guess the request's stop rule forbids. Its only checkable claim, the per-call draw count, would be a constant copied from the capture and then checked against the same capture. Ruling (a) in the shared context (pin 60 draws per call in order) therefore has no honest form here. Pinning a draw count needs a Go consumer of the draws, and none exists.

**What this changes from the request.**
- The request's test name `TestTracePinnedPl0027<Suffix>` is not used. The new tests are `TestCaptureLimitPl0027KeyCheck` and `TestCaptureLimitPl0027NoFieldInputs`, and the file is not named `tracepinned_*`. No trace-pinned evidence record backs them, so the trace-pinned name prefix would claim a port that does not exist.
- The hold token is not `trace-pinned`. `python3 -m harness.trace_pinned record` needs `--ported <changed non-test .go files>`, and this PR changes none. The plan runs no `record` and no pre-fire `check`. The orchestrator should not set `trace-pinned` in the frontmatter. The plan keeps `auto_merge: false` under the design-data-blocked hold below.
- **Residual unknown:** the field-value half of the routine stays unpinned and unported until jsb-native recaptures pl-0027 with the record values read on entry and written on exit. `TestCaptureLimitPl0027NoFieldInputs` turns that unknown into a local failure the day the richer capture lands.

## Must preserve

- none — the plan creates one new test file and appends one section to an existing doc; it changes no existing code path, guard, or test.

## Critical Files

- `engine/internal/sim/capturelimit_pl0027_test.go` — NEW (Create: key-check helper, synthetic subtests, live capture-limit test)
- `engine/docs/jsb-trace-capture.md` (modify: append the "Rows blocked on a richer capture" section)
- `engine/internal/sim/tracepinned_pl0025_test.go` (reference: SkipIfAbsent then MustLoad order and `rec.In` decoding)
- `engine/internal/jsbtrace/jsbtrace.go` (reference: `SkipIfAbsent`, `MustLoad`, record type)
- `engine/internal/sim/bucketweights.go` (reference: `scaledDraw`, the primitive a future port would call)
- `engine/internal/sim/sim.go` (reference: `Simulate` loops only over the schedule, the no-host evidence)

## Architectural trade-offs

- **Stop-and-record (B) over a draw-only loop (A).** Chosen: a test that fails when the capture gains field keys, plus a doc note. Rejected: a new Go loop over `scaledDraw` with invented record inputs. A has no production caller and would put an invented port into the engine, so a later reader could take the row as ported. B keeps the engine unchanged and makes the stop condition a check a test enforces.
- **Key-set tripwire over a draw-count pin.** Chosen: assert that `in` keys stay within `args`, `rand` and `out` keys within `ret`, plus a non-empty `rand`. Rejected: pinning the per-call draw count or argument count. Those numbers are capture content, and with no Go consumer the pin would compare the capture with itself.
- **Mutation targets sit in the test file.** The plan has no production Go code, so the executable mutations hit `extraCaptureKeys` and the `SkipIfAbsent` call inside the new test file, plus the new doc heading. Rows whose subject is the read-only capture carry `mutation-prose`. A production-code mutation target appears only when the real port lands.
- **File placement in `engine/internal/sim/`.** Chosen over `engine/internal/jsbtrace/` because the eventual port and its trace-pinned test will live in `sim`, and the new test file tells that future port to delete it.
## Verification Matrix

| # | What to verify | Test type | Timing | Test file / location |
|---|---------------|-----------|--------|---------------------|
| 1 | `extraCaptureKeys` reports an added field key: the `one field input` subtest gets `rating` and `two field inputs sorted` gets `a,z`; replacing `return extra, nil` with `return nil, nil` in `engine/internal/sim/capturelimit_pl0027_test.go` makes both subtests fail | CLI-executable | post-impl | `cd engine && go test -count=1 -v -run '^TestCaptureLimitPl0027KeyCheck$' ./internal/sim/` |
| 2 | Negative path: a non-object record (`[1,2]`) makes `extraCaptureKeys` return an error; replacing `return nil, err` with `return nil, nil` makes the `not an object` subtest fail | CLI-executable | post-impl | `cd engine && go test -count=1 -v -run '^TestCaptureLimitPl0027KeyCheck$' ./internal/sim/` |
| 3 | With the capture dir set, `TestCaptureLimitPl0027NoFieldInputs` passes: every pl-0027 record has a non-empty `rand`, its `in` keys stay within `args`, `rand`, and its `out` keys stay within `ret`; a recapture that adds any record field key makes it fail (mutation-prose: the asserted subject is the read-only jsb-native capture, which this plan may never edit) | CLI-executable | post-impl | `cd engine && JSB_TRACE_CAPTURE_DIR=/Users/ajaynicolas/GitHub/IBL5/jsb-native/captures go test -count=1 -v -run '^TestCaptureLimitPl0027NoFieldInputs$' ./internal/sim/ \| grep -q -- '--- PASS'` |
| 4 | Boundary: with `JSB_TRACE_CAPTURE_DIR` unset, `TestCaptureLimitPl0027NoFieldInputs` skips cleanly, as it will in CI; deleting the `jsbtrace.SkipIfAbsent(t, "pl-0027.jsonl")` call makes `MustLoad` fail the test, so no `--- SKIP` line prints | CLI-executable | post-impl | `cd engine && env -u JSB_TRACE_CAPTURE_DIR go test -count=1 -v -run '^TestCaptureLimitPl0027NoFieldInputs$' ./internal/sim/ \| grep -q -- '--- SKIP'` |
| 5 | The whole `sim` package test suite still passes with the new file, including the draw-site AST tests; a compile error or a new draw site in the new file would fail it (mutation-prose: regression run of existing tests this plan does not change) | CLI-executable | post-impl | `cd engine && go test -count=1 ./internal/sim/` |
| 6 | The new file is gofmt-clean and passes `go vet`; reindenting a line with spaces makes `gofmt -l` print the file and the row fail (mutation-prose: formatting and vet gate with no behavior of its own) | CLI-executable | post-impl | `cd engine && test -z "$(gofmt -l internal/sim/capturelimit_pl0027_test.go)" && go vet ./internal/sim/` |
| 7 | The doc records the pl-0027 stop under the new heading and names the guarding test; renaming the `## Rows blocked on a richer capture` heading makes the row fail | CLI-executable | post-impl | `grep -q '^## Rows blocked on a richer capture$' engine/docs/jsb-trace-capture.md && grep -q 'TestCaptureLimitPl0027NoFieldInputs' engine/docs/jsb-trace-capture.md` |
| 8 | The new test file and the added doc lines carry no JSB function name or address; pasting a `FUN_` name into the new section makes the row fail (mutation-prose: a one-off scan of added text, with no code path to mutate) (one-time-check: one scan of the added lines at plan execution) | CLI-executable | post-impl | `! grep -nE 'FUN_[0-9a-fA-F]\|0x00[0-9a-fA-F]{6}' engine/internal/sim/capturelimit_pl0027_test.go && ! git diff master -- engine/docs/jsb-trace-capture.md \| grep -E '^[+].*(FUN_\|0x00[0-9a-fA-F]{6})'` |
| 9 | Added prose passes the prose and doc gates; adding an em-dash sentence to the new section makes `bin/check-prose` exit 1 (mutation-prose: repo gates run over added lines, with no code path to mutate) | CLI-executable | post-impl | `bin/check-prose --since=master && bin/check-docs --since=master --no-staleness` |
| 10 | No-host evidence for the Approach: every non-test RNG draw site in `engine/internal/sim/` sits in an in-game file, and the output lists none of `sim.go`, `energy.go`, or the new test file (mutation-prose: a plan-time survey of existing code that this plan leaves unchanged) (one-time-check: one command's printed file list, compared by eye with the Approach list) | CLI-executable | post-impl | `cd engine && grep -lE 'Float64[(][)]\|Intn[(]' internal/sim/*.go \| grep -v _test.go` |

All verification is automated — no manual testing needed.

## Executable Mutations

```mutation
row: 1
file: engine/internal/sim/capturelimit_pl0027_test.go
match: return extra, nil
replace: return nil, nil
check: cd engine && go test -count=1 -run '^TestCaptureLimitPl0027KeyCheck$' ./internal/sim/
```

```mutation
row: 2
file: engine/internal/sim/capturelimit_pl0027_test.go
match: return nil, err
replace: return nil, nil
check: cd engine && go test -count=1 -run '^TestCaptureLimitPl0027KeyCheck$' ./internal/sim/
```

```mutation
row: 4
file: engine/internal/sim/capturelimit_pl0027_test.go
match: jsbtrace.SkipIfAbsent(t, "pl-0027.jsonl")
replace: // skip removed
check: cd engine && env -u JSB_TRACE_CAPTURE_DIR go test -count=1 -v -run '^TestCaptureLimitPl0027NoFieldInputs$' ./internal/sim/ | grep -q -- '--- SKIP'
```

```mutation
row: 7
file: engine/docs/jsb-trace-capture.md
match: ## Rows blocked on a richer capture
replace: ## Rows blocked
check: grep -q '^## Rows blocked on a richer capture$' engine/docs/jsb-trace-capture.md
```

Rows 3, 5, 6, 8, 9 and 10 carry `mutation-prose` in their cells.

## Out of Scope

- A Go port of FUN_004e4e90 and any new sim-day record loop in the engine. Both wait on a richer capture.
- A trace-pinned evidence file such as `engine/trace-evidence/jsb-port-pl-0027.json` (example), and the `python3 -m harness.trace_pinned record` and `check` runs. No ported `.go` file exists to name.
- Recapturing pl-0027 or updating its ledger row in jsb-native. jsb-native, `cleanroom/`, and `ibl-engine` are never edited.
- Retuning any fitted engine constant, and every other parity row.

## Automouse Hold Justification

**Category:** intrinsic — design-data-blocked: the capture lacks the record field values, so the field-value half of FUN_004e4e90 can be neither ported nor pinned, and only a richer jsb-native capture can unblock it.

**Decision:** Merge if you accept recording pl-0027 as blocked on a richer jsb-native capture, with no Go port and no trace-pinned evidence in this PR.

**Discharged by matrix rows:** 1, 2, 3, 4, 7, 10

The open fork is a program-scope call: stop here, or ask jsb-native for a recapture first. No test can settle it, because the data that would show a port correct does not exist yet.
