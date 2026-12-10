package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0036In is one capture input: the routine's stack arguments, its raw draws
// in draw order, and the fast-break flag at entry.
type pl0036In struct {
	Args      []int `json:"args"`
	Rand      []int `json:"rand"`
	FastBreak *int  `json:"fast_break"`
}

// pl0036Out is one capture output: the return register and the three stored
// draws, each already scaled to [0, 1).
type pl0036Out struct {
	Ret   *int     `json:"ret"`
	R4bf0 *float64 `json:"r_4bf0"`
	R4bf8 *float64 `json:"r_4bf8"`
	R4c00 *float64 `json:"r_4c00"`
}

// decodePl0036Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0036Record(inRaw, outRaw json.RawMessage) (pl0036In, pl0036Out, error) {
	var in pl0036In
	var out pl0036Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 3:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 3; port blocked", len(in.Rand))
	case len(in.Args) < 3:
		return in, out, fmt.Errorf("capture in carries %d args, want at least 3; port blocked", len(in.Args))
	case in.FastBreak == nil:
		return in, out, errors.New("capture in carries no fast_break; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	case out.R4bf0 == nil || out.R4bf8 == nil || out.R4c00 == nil:
		return in, out, errors.New("capture out lacks one of the three stored draws; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0036DefensiveReboundTextDraws replays every capture record
// through defensiveReboundTextDraws. Per record it asserts that the port takes
// exactly the three captured raw draws, in order, and that the three values it
// returns equal the three values JSB stored, bit for bit. It also pins that JSB
// runs the routine only with the fast-break flag set, the branch the engine
// takes on a defensive board when the rebound-follow roll passes, and that the
// routine returns its string-buffer argument (the third argument) in the return
// register. It pins the DrawSites label too, so the replay matches the JSB draw
// log's wrapper tag.
func TestTracePinnedPl0036DefensiveReboundTextDraws(t *testing.T) {
	if got := DrawSites["sim.defensiveReboundTextDraws"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.defensiveReboundTextDraws] = %q, want FUN_005c6100", got)
	}
	c := jsbtrace.MustLoad(t, "pl-0036.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		in, out, err := decodePl0036Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := defensiveReboundTextDraws(r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != "sim.defensiveReboundTextDraws" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from defensiveReboundTextDraws", i, j, d[j], in.Rand[j])
			}
		}
		want := [3]float64{*out.R4bf0, *out.R4bf8, *out.R4c00}
		if got != want {
			t.Fatalf("record %d: stored draws %v, capture %v", i, got, want)
		}
		if *in.FastBreak != 1 {
			t.Fatalf("record %d: fast_break %d at entry, want 1", i, *in.FastBreak)
		}
		if *out.Ret != in.Args[2] {
			t.Fatalf("record %d: ret %d, want the third argument %d", i, *out.Ret, in.Args[2])
		}
	}
	t.Logf("pinned %d capture records", len(c.Records))
}
