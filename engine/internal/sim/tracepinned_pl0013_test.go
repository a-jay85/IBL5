package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0013Player is one lineup slot in a capture input.
type pl0013Player struct {
	Slot int     `json:"slot"`
	Idx  int     `json:"idx"`
	I24  int     `json:"i24"`
	D64  int     `json:"id64"`
	D80  int     `json:"id80"`
	D90  float64 `json:"d90"`
	DB0  float64 `json:"db0"`
	DC8  float64 `json:"dc8"`
}

// pl0013In is one capture input: the raw draws, the ball handler's slot, the
// offense lineup and each lineup player's values.
type pl0013In struct {
	Rand    []int          `json:"rand"`
	CurSlot int            `json:"cur_slot"`
	Lineup  []int          `json:"lineup"`
	Players []pl0013Player `json:"players"`
}

// pl0013Out is one capture output: the picked slot, 0 for no pass.
type pl0013Out struct {
	Ret *int `json:"ret"`
}

// TestTracePinnedPl0013PassTarget replays every capture record through
// selectPassTarget. It asserts the pick takes exactly the captured raw draws in
// order, logs them under the FUN_005c6100 label as api "raw", and returns the
// captured slot at every record.
func TestTracePinnedPl0013PassTarget(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0013.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	picked := map[int]int{}
	for i, rec := range c.Records {
		var in pl0013In
		var out pl0013Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if out.Ret == nil {
			t.Fatalf("record %d: capture output has no ret", i)
		}
		if len(in.Players) != 5 || len(in.Lineup) != 5 {
			t.Fatalf("record %d: %d players and %d lineup entries, want 5 each", i, len(in.Players), len(in.Lineup))
		}
		if in.CurSlot < slotPG || in.CurSlot > slotC {
			t.Fatalf("record %d: ball handler slot %d is outside 1..5", i, in.CurSlot)
		}

		var players [5]passTargetPlayer
		var seen [5]bool
		for _, p := range in.Players {
			if p.Slot < slotPG || p.Slot > slotC || seen[p.Slot-1] {
				t.Fatalf("record %d: bad or repeated slot %d", i, p.Slot)
			}
			if in.Lineup[p.Slot-1] != p.Idx {
				t.Fatalf("record %d: slot %d holds player %d, lineup says %d", i, p.Slot, p.Idx, in.Lineup[p.Slot-1])
			}
			seen[p.Slot-1] = true
			players[p.Slot-1] = passTargetPlayer{
				energy: float64(p.I24),
				d64:    float64(p.D64),
				d80:    float64(p.D80),
				d90:    p.D90,
				db0:    p.DB0,
				dc8:    p.DC8,
			}
		}

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := selectPassTarget(players, in.CurSlot, r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].Value != in.Rand[j] || d[j].API != "raw" || d[j].Caller != "sim.selectPassTarget" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from sim.selectPassTarget", i, j, d[j], in.Rand[j])
			}
		}
		if got != *out.Ret {
			t.Fatalf("record %d: selectPassTarget = %d, capture = %d", i, got, *out.Ret)
		}
		if got == in.CurSlot {
			t.Fatalf("record %d: picked the ball handler's own slot %d", i, got)
		}
		picked[got]++
	}
	if got := DrawSites["sim.selectPassTarget"]; got != "FUN_005c6100" {
		t.Errorf("DrawSites[sim.selectPassTarget] = %q, want FUN_005c6100", got)
	}
	// The capture must exercise both the no-pass result and every slot, or an
	// exact match over the records proves less than it claims.
	for s := 0; s <= slotC; s++ {
		if picked[s] == 0 {
			t.Errorf("capture never picks %d; picks = %v", s, picked)
		}
	}
	t.Logf("pinned %d capture records; picks = %v", len(c.Records), picked)
}
