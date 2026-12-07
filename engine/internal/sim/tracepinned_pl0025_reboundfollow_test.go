package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Capture caller ids for the rebound-follow roll and the draws that may come
// right after it in the pl-0025 stream.
const (
	pl0025ReboundFollowCaller = 5074957 // the rebound-follow roll, scale 1.0
	pl0025DRBTextCaller1      = 5168104 // first of the three defensive-board play-by-play draws
	pl0025DRBTextCaller2      = 5168124
	pl0025DRBTextCaller3      = 5168144
	pl0025ORBRetainCaller     = 5075422 // offensive-board retention roll, taken only above the cut
)

type pl0025ReboundFollowIn struct {
	Caller int     `json:"caller"`
	Param  float64 `json:"param"`
	Rand   []int   `json:"rand"`
}

type pl0025ReboundFollowOut struct {
	Value float64 `json:"value"`
}

// TestTracePinnedPl0025ReboundFollow replays every capture record and holds
// each to one raw draw whose scaled value equals the capture's out.value. Every rebound-follow record
// then replays through reboundFollowRoll. The capture logs every draw of this
// wrapper in order, so the record after the roll shows which branch JSB took:
// the three defensive-board text draws or the offensive-board retention roll
// mean the roll passed the cut; anything else means it did not. The test
// asserts reboundFollowRoll agrees on every record, that reboundOutcome arms
// the fast break exactly when it passes, and, on each defensive-board arm,
// that the roll plus defensiveReboundTextDraws take the four captured draws in
// order with the text values equal to the captured scaled draws.
func TestTracePinnedPl0025ReboundFollow(t *testing.T) {
	if got := DrawSites["sim.reboundFollowRoll"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.reboundFollowRoll] = %q, want FUN_005c6100", got)
	}
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	ins := make([]pl0025ReboundFollowIn, len(c.Records))
	rets := make([]int, len(c.Records))
	for i, rec := range c.Records {
		var out pl0025ReboundFollowOut
		if err := json.Unmarshal(rec.In, &ins[i]); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(ins[i].Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(ins[i].Rand))
		}
		if got := pl0025Scaled(pl0025In{Param: ins[i].Param, Rand: ins[i].Rand}); got != out.Value {
			t.Fatalf("record %d: scaled draw %v, capture value %v", i, got, out.Value)
		}
		rets[i] = ins[i].Rand[0]
	}

	var drbArmed, orbArmed, unarmed int
	for i, in := range ins {
		if in.Caller != pl0025ReboundFollowCaller {
			continue
		}
		if in.Param != 1 {
			t.Fatalf("record %d: rebound-follow scale %v, want 1", i, in.Param)
		}
		if i+1 >= len(ins) {
			t.Fatalf("record %d: capture ends on a rebound-follow roll", i)
		}
		drbText := i+3 < len(ins) &&
			ins[i+1].Caller == pl0025DRBTextCaller1 &&
			ins[i+2].Caller == pl0025DRBTextCaller2 &&
			ins[i+3].Caller == pl0025DRBTextCaller3
		orbRetain := ins[i+1].Caller == pl0025ORBRetainCaller
		wantPass := drbText || orbRetain

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := reboundFollowRoll(r)
		d := r.Draws()
		if len(d) != 1 || d[0].API != "raw" || d[0].Value != rets[i] || d[0].Caller != "sim.reboundFollowRoll" {
			t.Fatalf("record %d: draws %+v, want one raw %d from reboundFollowRoll", i, d, rets[i])
		}
		if got != wantPass {
			t.Fatalf("record %d: raw %d passes the cut = %v, capture branch says %v", i, rets[i], got, wantPass)
		}
		switch {
		case drbText:
			drbArmed++
			if reboundOutcome(got) != possDRB {
				t.Fatalf("record %d: armed defensive board gives %v, want possDRB", i, reboundOutcome(got))
			}
			stream := []int{rets[i], rets[i+1], rets[i+2], rets[i+3]}
			rr, err := rng.NewReplay(stream)
			if err != nil {
				t.Fatalf("record %d: replay: %v", i, err)
			}
			if !reboundFollowRoll(rr) {
				t.Fatalf("record %d: roll failed the cut on replay", i)
			}
			text := defensiveReboundTextDraws(rr)
			if n := len(rr.Draws()); n != len(stream) {
				t.Fatalf("record %d: took %d draws, want %d", i, n, len(stream))
			}
			for j := range text {
				want := float64(rets[i+1+j]) * (1.0 / (rng.RawMax + 1)) * ins[i+1+j].Param
				if text[j] != want {
					t.Fatalf("record %d: text draw %d = %v, capture gives %v", i, j, text[j], want)
				}
			}
		case orbRetain:
			orbArmed++
		default:
			unarmed++
			if reboundOutcome(got) != possNormal {
				t.Fatalf("record %d: unarmed board gives %v, want possNormal", i, reboundOutcome(got))
			}
		}
	}
	if drbArmed == 0 || orbArmed == 0 || unarmed == 0 {
		t.Fatalf("branch coverage: %d defensive arms, %d offensive passes, %d below the cut; want each > 0", drbArmed, orbArmed, unarmed)
	}
	t.Logf("rebound-follow rolls: %d defensive arms, %d offensive passes, %d below the cut", drbArmed, orbArmed, unarmed)
}
