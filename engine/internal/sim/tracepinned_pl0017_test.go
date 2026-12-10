package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0017Player is one lineup player's turnover composite (the usage-shrunk
// TOV/MIN×48 value the offensive sum reads).
type pl0017Player struct {
	TOV *float64 `json:"0xde0"`
}

// pl0017In is one capture input: the half-court flag, the offense's team
// index (1 or 2), the home-court delta size, the five lineup players in
// lineup order, and the draws.
type pl0017In struct {
	HCAFlag int            `json:"hca_flag"`
	Side    int            `json:"side"`
	HCACoef float64        `json:"hca_coef"`
	Players []pl0017Player `json:"players"`
	Rand    []int          `json:"rand"`
}

// pl0017Out is the routine's copy of the five turnover composites, its five
// running-sum slots, and the value it returns.
type pl0017Out struct {
	CopyDE0 []float64 `json:"copy_de0"`
	Prefix  []float64 `json:"prefix"`
	Value   float64   `json:"value"`
}

// TestTracePinnedPl0017OffQualityHCA replays every capture record through
// offQualityRunningSum and asserts exact equality on the returned value and
// all five running-sum slots. The routine takes no draws. The delta fed in is
// (side·2 − 3)·hcaMagnitude, so the Go constant is checked against the
// capture's delta size on every record. The input's own prefix field is never
// read: the capture stores it after the call, so it would match trivially.
func TestTracePinnedPl0017OffQualityHCA(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0017.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	ei := newEngineInit()
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "hca_flag", "side", "hca_coef", "players", "rand")
		requireKeys(t, i, "out", rec.Out, "copy_de0", "prefix", "value")
		var in pl0017In
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		var out pl0017Out
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 0 {
			t.Fatalf("record %d: %d draws, want 0", i, len(in.Rand))
		}
		if in.HCAFlag != 1 {
			t.Fatalf("record %d: hca_flag %d, want 1 (half-court)", i, in.HCAFlag)
		}
		if in.Side != 1 && in.Side != 2 {
			t.Fatalf("record %d: side %d, want 1 or 2", i, in.Side)
		}
		if in.HCACoef != ei.hcaMagnitude {
			t.Fatalf("record %d: hca_coef %v, want hcaMagnitude %v", i, in.HCACoef, ei.hcaMagnitude)
		}
		if len(in.Players) != 5 || len(out.CopyDE0) != 5 || len(out.Prefix) != 5 {
			t.Fatalf("record %d: %d players, %d copies, %d slots, want 5 each",
				i, len(in.Players), len(out.CopyDE0), len(out.Prefix))
		}

		terms := make([]float64, 5)
		for s, p := range in.Players {
			if p.TOV == nil {
				t.Fatalf("record %d: player %d lacks 0xde0; port blocked", i, s)
			}
			terms[s] = *p.TOV
			if out.CopyDE0[s] != terms[s] {
				t.Errorf("record %d: copy %d is %v, want the player's composite %v", i, s, out.CopyDE0[s], terms[s])
			}
		}

		hca := float64(in.Side*2-3) * ei.hcaMagnitude
		prefix := make([]float64, 5)
		got := offQualityRunningSum(terms, hca, prefix)
		if got != out.Value {
			t.Errorf("record %d: value %v, want %v", i, got, out.Value)
		}
		for s := range prefix {
			if prefix[s] != out.Prefix[s] {
				t.Errorf("record %d: slot %d is %v, want %v", i, s, prefix[s], out.Prefix[s])
			}
		}
	}
}
