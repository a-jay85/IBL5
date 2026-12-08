package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0029In is one capture input: the raw draws, the live league STL/48, the
// cap base the routine builds from it, and the five defenders' STL/MIN×44
// values in lineup order with their sum.
type pl0029In struct {
	Rand        []int     `json:"rand"`
	LeagueSTL48 *float64  `json:"league_stl48"`
	CapParam    *float64  `json:"cap_param"`
	DD0         []float64 `json:"dd0"`
	DD0Sum      *float64  `json:"dd0_sum"`
}

// pl0029Out is one capture output. The routine returns its value on the FPU
// stack, and the hook logged only the integer return register. That register
// tells the capped and uncapped paths apart and holds nothing else.
type pl0029Out struct {
	Ret *int `json:"ret"`
}

// decodePl0029Record decodes one record and fails loudly when a field the
// port reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0029Record(inRaw, outRaw json.RawMessage) (pl0029In, pl0029Out, error) {
	var in pl0029In
	var out pl0029Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) == 0:
		return in, out, errors.New("capture in carries no rand draw; port blocked")
	case in.LeagueSTL48 == nil:
		return in, out, errors.New("capture in carries no league_stl48; port blocked")
	case in.CapParam == nil:
		return in, out, errors.New("capture in carries no cap_param; port blocked")
	case len(in.DD0) != 5:
		return in, out, fmt.Errorf("capture in carries %d dd0 values, want 5; port blocked", len(in.DD0))
	case in.DD0Sum == nil:
		return in, out, errors.New("capture in carries no dd0_sum; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0029DefMatchupQuality replays every capture record through
// defMatchupQuality. Per record it asserts exact equality on the cap base, the
// one raw draw, and the pre-cap total. Across records it asserts that the
// port's capped/uncapped call splits the records onto exactly two distinct
// return-register values, one per path, and that both paths occur.
//
// The capture does not hold the routine's floating-point return, so this test
// cannot pin the returned value itself. engine/docs/jsb-trace-capture.md
// records the gap.
func TestTracePinnedPl0029DefMatchupQuality(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0029.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	retPath := map[int]bool{}
	pathCount := map[bool]int{}
	for i, rec := range c.Records {
		in, out, err := decodePl0029Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if got := *in.LeagueSTL48 * defQualityCapTeamMult; got != *in.CapParam {
			t.Fatalf("record %d: cap base %v, capture %v", i, got, *in.CapParam)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		var stl [5]float64
		copy(stl[:], in.DD0)
		got := defMatchupQuality(stl, *in.LeagueSTL48, r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].Value != in.Rand[j] || d[j].API != "raw" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d", i, j, d[j], in.Rand[j])
			}
		}
		if got.total != *in.DD0Sum {
			t.Fatalf("record %d: total %v, capture dd0_sum %v", i, got.total, *in.DD0Sum)
		}
		ceiling := *in.CapParam * defQualityCapMultiplier
		if got.capped != (got.total > ceiling) {
			t.Fatalf("record %d: capped = %v with total %v and cap %v", i, got.capped, got.total, ceiling)
		}
		if got.capped {
			if got.value > ceiling*(1+1e-15) {
				t.Fatalf("record %d: capped value %v is above the cap %v", i, got.value, ceiling)
			}
		} else if got.value != got.total {
			t.Fatalf("record %d: uncapped value %v differs from total %v", i, got.value, got.total)
		}
		if prev, seen := retPath[*out.Ret]; seen && prev != got.capped {
			t.Fatalf("record %d: ret %d seen on both the capped and uncapped paths", i, *out.Ret)
		}
		retPath[*out.Ret] = got.capped
		pathCount[got.capped]++
	}
	if len(retPath) != 2 {
		t.Fatalf("capture holds %d distinct ret values, want 2 (one per path): %v", len(retPath), retPath)
	}
	if pathCount[true] == 0 || pathCount[false] == 0 {
		t.Fatalf("capture must exercise both paths; counts = %v", pathCount)
	}
	t.Logf("pinned %d capture records; capped=%d uncapped=%d", len(c.Records), pathCount[true], pathCount[false])
}

func TestDefMatchupQualityCapRescale(t *testing.T) {
	r, err := rng.NewReplay([]int{0})
	if err != nil {
		t.Fatal(err)
	}
	got := defMatchupQuality([5]float64{4, 4, 4, 4, 4}, 2.0, r)
	if !got.capped || got.total != 20 || got.value != (15.0/20.0)*20.0 {
		t.Fatalf("got %+v, want capped total 20 value 15", got)
	}
}

func TestDefMatchupQualityExhaustedStreamPanics(t *testing.T) {
	r, err := rng.NewReplay(nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		v := recover()
		if _, ok := v.(*rng.ExhaustedError); !ok {
			t.Fatalf("recovered %v, want *rng.ExhaustedError", v)
		}
	}()
	defMatchupQuality([5]float64{}, 2.0, r)
	t.Fatal("no panic on an empty stream")
}

func TestPl0029DecodeRejectsMissingFields(t *testing.T) {
	const full = `"league_stl48":2,"cap_param":10,"dd0":[1,2,3,4,5],"dd0_sum":15`
	cases := []struct {
		name, in, out, wantErr string
	}{
		{"missing rand", `{` + full + `}`, `{"ret":1}`, "rand"},
		{"missing league", `{"rand":[3],"cap_param":10,"dd0":[1,2,3,4,5],"dd0_sum":15}`, `{"ret":1}`, "league_stl48"},
		{"missing cap", `{"rand":[3],"league_stl48":2,"dd0":[1,2,3,4,5],"dd0_sum":15}`, `{"ret":1}`, "cap_param"},
		{"short dd0", `{"rand":[3],"league_stl48":2,"cap_param":10,"dd0":[1,2],"dd0_sum":15}`, `{"ret":1}`, "dd0"},
		{"missing sum", `{"rand":[3],"league_stl48":2,"cap_param":10,"dd0":[1,2,3,4,5]}`, `{"ret":1}`, "dd0_sum"},
		{"near-miss ret key", `{"rand":[3],` + full + `}`, `{"retval":1}`, "ret"},
		{"well formed", `{"rand":[3],` + full + `}`, `{"ret":0}`, ""},
	}
	for _, tc := range cases {
		_, _, err := decodePl0029Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
		if tc.wantErr == "" {
			if err != nil {
				t.Errorf("%s: unexpected error %v", tc.name, err)
			}
			continue
		}
		if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
			t.Errorf("%s: err = %v, want one naming %q", tc.name, err, tc.wantErr)
		}
	}
}

// TestTracePinnedPl0029LiveDraw pins the live wiring of the defensive lineup
// sum. For every capture record it replays the record's draws through
// andOneAndFoulWeights on the rating path (no DF0, so no and-one redraw and
// no foul floor redraw). The call must take exactly the one capture draw,
// as a raw draw from sim.randInt, whose DrawSites label is FUN_0047f5a0.
func TestTracePinnedPl0029LiveDraw(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0029.jsonl")
	off, defenders, def := team18VsTeam2(t)
	noDF0 := *def
	noDF0.DF0 = nil
	for i, rec := range c.Records {
		in, _, err := decodePl0029Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		for _, halfCourt := range []bool{true, false} {
			r, err := rng.NewReplay(in.Rand)
			if err != nil {
				t.Fatalf("record %d: replay: %v", i, err)
			}
			andOneAndFoulWeights(off[0], off, defenders, &noDF0, staticBucket3League, 0.2, 0.2, 0.5, 0.1, halfCourt, r)
			d := r.Draws()
			if len(d) != len(in.Rand) {
				t.Fatalf("record %d halfCourt=%v: took %d draws, capture holds %d", i, halfCourt, len(d), len(in.Rand))
			}
			for j := range d {
				if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != "sim.randInt" {
					t.Fatalf("record %d halfCourt=%v: draw %d = %+v, want raw %d from sim.randInt", i, halfCourt, j, d[j], in.Rand[j])
				}
				if got := DrawSites[d[j].Caller]; got != "FUN_0047f5a0" {
					t.Fatalf("record %d: DrawSites[%q] = %q, want FUN_0047f5a0", i, d[j].Caller, got)
				}
			}
		}
	}
}
