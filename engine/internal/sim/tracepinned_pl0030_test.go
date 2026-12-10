package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0030In is one capture input: the routine's stack arguments, its raw draws
// in draw order, and the stealer's player index (also the fourth argument).
type pl0030In struct {
	Args      []int `json:"args"`
	Rand      []int `json:"rand"`
	PlayerIdx *int  `json:"player_idx"`
}

// pl0030Out is one capture output: the return register and the three stored
// draws, each already scaled to [0, 1).
type pl0030Out struct {
	Ret   *int     `json:"ret"`
	R4bf0 *float64 `json:"r4bf0"`
	R4bf8 *float64 `json:"r4bf8"`
	R4c00 *float64 `json:"r4c00"`
}

// decodePl0030Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0030Record(inRaw, outRaw json.RawMessage) (pl0030In, pl0030Out, error) {
	var in pl0030In
	var out pl0030Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 3:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 3; port blocked", len(in.Rand))
	case len(in.Args) < 4:
		return in, out, fmt.Errorf("capture in carries %d args, want at least 4; port blocked", len(in.Args))
	case in.PlayerIdx == nil:
		return in, out, errors.New("capture in carries no player_idx; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	case out.R4bf0 == nil || out.R4bf8 == nil || out.R4c00 == nil:
		return in, out, errors.New("capture out lacks one of the three stored draws; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0030StealTextDraws replays every capture record through
// stealTextDraws. Per record it asserts that the port takes exactly the three
// captured raw draws, in order, and that the three values it returns equal the
// three values JSB stored, bit for bit. The routine returns its string-buffer
// argument (the third argument) in the return register. This engine writes no
// play-by-play text, so the test pins that relation only to account for every
// out key. It also pins the DrawSites label: the JSB draw log tags these draws
// with the rand wrapper, so the engine label must be that wrapper too, or every
// credited steal shows up as a caller mismatch in the week replay.
func TestTracePinnedPl0030StealTextDraws(t *testing.T) {
	if got := DrawSites["sim.stealTextDraws"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.stealTextDraws] = %q, want FUN_005c6100", got)
	}
	c := jsbtrace.MustLoad(t, "pl-0030.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		in, out, err := decodePl0030Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := stealTextDraws(r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != "sim.stealTextDraws" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from stealTextDraws", i, j, d[j], in.Rand[j])
			}
		}
		want := [3]float64{*out.R4bf0, *out.R4bf8, *out.R4c00}
		if got != want {
			t.Fatalf("record %d: stored draws %v, capture %v", i, got, want)
		}
		if *in.PlayerIdx != in.Args[3] {
			t.Fatalf("record %d: player_idx %d, want the fourth argument %d", i, *in.PlayerIdx, in.Args[3])
		}
		if *out.Ret != in.Args[2] {
			t.Fatalf("record %d: ret %d, want the third argument %d", i, *out.Ret, in.Args[2])
		}
	}
	t.Logf("pinned %d capture records", len(c.Records))
}
