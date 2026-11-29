package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0009OpeningIn is one rand_int record of pl-0005.jsonl: the return address of
// the call, the bound, and the raw draws it consumed, in draw order.
type pl0009OpeningIn struct {
	Caller int   `json:"caller"`
	Max    int   `json:"max"`
	Rand   []int `json:"rand"`
}

const (
	pl0005CallerTip    = 5113047 // 0x4e04d7
	pl0005CallerCoin   = 5080602 // 0x4d861a
	pl0005CallerSlot   = 5080712 // 0x4d8688
	pl0005CallerRoll   = 5080740 // 0x4d86a4
	pl0005CallerRepick = 5082062 // 0x4d8bce

	pl0005CoinCount = 961 // counted on the committed pl-0005.jsonl
	pl0005PairCount = 348 // counted on the committed pl-0005.jsonl
)

// pl0009OpeningRec is one decoded pl-0005.jsonl record.
type pl0009OpeningRec struct {
	in  pl0009OpeningIn
	ret int
}

func loadPl0009OpeningRecords(t *testing.T) []pl0009OpeningRec {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0005.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	recs := make([]pl0009OpeningRec, len(c.Records))
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "caller", "max", "rand")
		requireKeys(t, i, "out", rec.Out, "ret")
		var out pl0005Out
		if err := json.Unmarshal(rec.In, &recs[i].in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		recs[i].ret = out.Ret
	}
	return recs
}

// TestTracePinnedPl0009Opening pins the possession opening on the capture: the
// order and bounds of the coin, slot and roll draws.
func TestTracePinnedPl0009Opening(t *testing.T) {
	recs := loadPl0009OpeningRecords(t)
	assertPl0009CaptureStructure(t, recs)
}

// assertPl0009CaptureStructure checks that every opening is a coin, or a coin
// followed by a slot and a roll, and that the shot-type re-pick comes next.
func assertPl0009CaptureStructure(t *testing.T, recs []pl0009OpeningRec) {
	t.Helper()
	bounds := map[int]int{pl0005CallerCoin: 2, pl0005CallerSlot: slotC, pl0005CallerRoll: 18}
	callerAt := func(i int) int {
		if i < 0 || i >= len(recs) {
			return 0
		}
		return recs[i].in.Caller
	}
	var coins, slots, rolls int
	for i, rec := range recs {
		caller := rec.in.Caller
		bound, opening := bounds[caller]
		if !opening {
			continue
		}
		if rec.in.Max != bound {
			t.Fatalf("record %d: caller %#x has max %d, want %d", i, caller, rec.in.Max, bound)
		}
		if len(rec.in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw, got %d", i, len(rec.in.Rand))
		}
		var ends bool
		switch caller {
		case pl0005CallerCoin:
			coins++
			ends = callerAt(i+1) != pl0005CallerSlot
		case pl0005CallerSlot:
			slots++
			if callerAt(i-1) != pl0005CallerCoin || callerAt(i+1) != pl0005CallerRoll {
				t.Fatalf("record %d: slot record is not between a coin and a roll (callers %#x, %#x)", i, callerAt(i-1), callerAt(i+1))
			}
		case pl0005CallerRoll:
			rolls++
			if callerAt(i-1) != pl0005CallerSlot {
				t.Fatalf("record %d: roll record does not follow a slot record (caller %#x)", i, callerAt(i-1))
			}
			ends = true
		}
		if ends && callerAt(i+1) != pl0005CallerRepick {
			t.Fatalf("record %d: opening is followed by caller %#x, want the re-pick %#x", i, callerAt(i+1), pl0005CallerRepick)
		}
	}
	if coins != pl0005CoinCount {
		t.Fatalf("counted %d coin records, want %d", coins, pl0005CoinCount)
	}
	if slots != pl0005PairCount || rolls != pl0005PairCount {
		t.Fatalf("counted %d slot and %d roll records, want %d of each", slots, rolls, pl0005PairCount)
	}
}
