package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0016Slot is one lineup slot of the row the matchup routine walks: the
// player index, his NonMatchedTerm (f350), and his assists per 48 (fdc8).
type pl0016Slot struct {
	Idx  int     `json:"idx"`
	F350 float64 `json:"f350"`
	FDC8 float64 `json:"fdc8"`
}

// pl0016In is one capture input: the ball handler's slot, index, composite
// rating, and energy, the pass-target slot, the league assists-per-48 rate for
// slots 1 to 5, the Phase 4 accumulator, the five lineup slots, and the draws.
type pl0016In struct {
	PosSlot     int          `json:"pos_slot"`
	BH          int          `json:"bh"`
	PassSlot    int          `json:"pass_slot"`
	Rating      int          `json:"bh_rating_210"`
	Energy      int          `json:"bh_energy_24"`
	LeagueAST48 []float64    `json:"league_ast48"`
	E33F0       float64      `json:"e33f0"`
	Def         []pl0016Slot `json:"def"`
	Rand        []int        `json:"rand"`
}

// pl0016Out is the routine's Phase 3 sum, Phase 1 rating term, and result.
type pl0016Out struct {
	Acc        float64 `json:"acc"`
	Normalized float64 `json:"normalized"`
	Result     float64 `json:"result"`
}

// TestTracePinnedPl0016MatchupQuality replays every capture record through
// matchupQualityParts and asserts exact equality on all three out values. The
// routine takes no draws, so every record's rand list must be empty. The row
// it walks is the ball handler's own lineup: every record holds the ball
// handler at his own slot.
func TestTracePinnedPl0016MatchupQuality(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0016.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "pos_slot", "bh", "pass_slot", "bh_rating_210",
			"bh_energy_24", "league_ast48", "e33f0", "def", "rand")
		requireKeys(t, i, "out", rec.Out, "acc", "normalized", "result")
		var in pl0016In
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		var out pl0016Out
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 0 {
			t.Fatalf("record %d: %d draws, want 0", i, len(in.Rand))
		}
		if len(in.Def) != 5 || len(in.LeagueAST48) != 5 {
			t.Fatalf("record %d: %d lineup slots and %d league rates, want 5 and 5", i, len(in.Def), len(in.LeagueAST48))
		}
		if in.Def[in.PosSlot-1].Idx != in.BH {
			t.Fatalf("record %d: slot %d holds %d, want the ball handler %d", i, in.PosSlot, in.Def[in.PosSlot-1].Idx, in.BH)
		}

		bh := onCourt{Player: bundle.Player{PID: in.BH, FGP: in.Rating}, slot: in.PosSlot, energy: in.Energy}
		lineup := make([]onCourt, 5)
		var league [6]float64
		for s := 1; s <= 5; s++ {
			d := in.Def[s-1]
			lineup[s-1] = onCourt{Player: bundle.Player{PID: d.Idx, NonMatchedTerm: d.F350, DefAST48: d.FDC8}, slot: s}
			league[s] = in.LeagueAST48[s-1]
		}

		acc, normalized, result := matchupQualityParts(bh, in.PassSlot, lineup, league, in.E33F0)
		if acc != out.Acc || normalized != out.Normalized || result != out.Result {
			t.Errorf("record %d: got acc %v normalized %v result %v, want %v %v %v",
				i, acc, normalized, result, out.Acc, out.Normalized, out.Result)
		}
	}
}
