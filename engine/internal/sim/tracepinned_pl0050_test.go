package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0050In is one capture input: the defender, their three game plan settings
// (focus, offensive and defensive intensity), the raw draws, and their four
// defense ratings (outside, drive, post, transition) before the call.
type pl0050In struct {
	PID   *int  `json:"pid_140"`
	Focus *int  `json:"copy_d44"`
	OffIn *int  `json:"copy_d48"`
	DefIn *int  `json:"copy_d4c"`
	Rand  []int `json:"rand"`
	OD    *int  `json:"v1d4_before"`
	DD    *int  `json:"v1dc_before"`
	PD    *int  `json:"v1e4_before"`
	TD    *int  `json:"v1ec_before"`
}

// pl0050Out is the same four ratings after the call.
type pl0050Out struct {
	OD *int `json:"v1d4_after"`
	DD *int `json:"v1dc_after"`
	PD *int `json:"v1e4_after"`
	TD *int `json:"v1ec_after"`
}

// TestTracePinnedPl0050DefenseGamePlan replays every capture record through
// defenseGamePlan and asserts the four ratings and the draws exactly. Most
// captured defenders have all three settings at 0. The test fails if the capture
// holds no defender with a setting, because the rolls would then go untested.
// TestDefenseGamePlanSettings covers the settings no capture holds.
func TestTracePinnedPl0050DefenseGamePlan(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0050.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	planned := 0
	for i, rec := range c.Records {
		var in pl0050In
		var out pl0050Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		for _, p := range []*int{
			in.PID, in.Focus, in.OffIn, in.DefIn, in.OD, in.DD, in.PD, in.TD, out.OD, out.DD, out.PD, out.TD,
		} {
			if p == nil {
				t.Fatalf("record %d: a field the test reads is missing", i)
			}
		}
		if in.Rand == nil {
			t.Fatalf("record %d: no rand list", i)
		}
		if *in.Focus != 0 || *in.OffIn != 0 || *in.DefIn != 0 {
			planned++
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		p := bundle.Player{
			PID: *in.PID, DCDf: *in.Focus, DCOi: *in.OffIn, DCDi: *in.DefIn,
			OD: *in.OD, DD: *in.DD, PD: *in.PD, TD: *in.TD,
		}
		got := defenseGamePlan(onCourt{Player: p}, r).Player

		want := p
		want.OD, want.DD, want.PD, want.TD = *out.OD, *out.DD, *out.PD, *out.TD
		if got != want {
			t.Errorf("record %d: OD DD PD TD = %d %d %d %d, want %d %d %d %d",
				i, got.OD, got.DD, got.PD, got.TD, want.OD, want.DD, want.PD, want.TD)
		}
		if n := len(r.Draws()); n != len(in.Rand) {
			t.Errorf("record %d: took %d draws, capture holds %d", i, n, len(in.Rand))
		}
	}
	if planned == 0 {
		t.Error("capture holds no defender with a game plan setting")
	}
}
