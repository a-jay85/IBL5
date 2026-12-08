package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0009OpeningCapture is the older pl-0005 capture, taken at jsb-native commit
// 06fe31c. Its records carry the caller's return address. The re-capture in
// pl-0005.jsonl dropped that field, and these tests sort records by it.
const pl0009OpeningCapture = "pl-0005-06fe31c.jsonl"

// pl0009OpeningIn is one rand_int record of pl0009OpeningCapture: the return
// address of the call, the bound, and the raw draws it consumed, in draw order.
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

	pl0005CoinCount = 961 // counted on pl0009OpeningCapture
	pl0005PairCount = 348 // counted on pl0009OpeningCapture
)

// pl0009OpeningRec is one decoded pl0009OpeningCapture record.
type pl0009OpeningRec struct {
	in  pl0009OpeningIn
	ret int
}

func loadPl0009OpeningRecords(t *testing.T) []pl0009OpeningRec {
	t.Helper()
	c := jsbtrace.MustLoad(t, pl0009OpeningCapture)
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
// order and bounds of the coin, slot and roll draws, the values transitionOpening
// returns from the captured raws, and the draws a game makes up to the first
// pass-target pick.
func TestTracePinnedPl0009Opening(t *testing.T) {
	recs := loadPl0009OpeningRecords(t)
	assertPl0009CaptureStructure(t, recs)
	assertPl0009OpeningReplay(t, recs)
	assertPl0009GameStart(t, recs)
}

// assertPl0009OpeningReplay replays every captured opening through
// transitionOpening and requires the captured returns from exactly those raws.
// It also requires that some captured roll differs under a bound one too high,
// so the roll comparison can tell the two bounds apart.
func assertPl0009OpeningReplay(t *testing.T, recs []pl0009OpeningRec) {
	t.Helper()
	p := mkPlayer(1, 7, slotPG, 46)
	offense := fiveSlotTeam(p)
	var offByOne int
	for i, rec := range recs {
		if rec.in.Caller != pl0005CallerCoin {
			continue
		}
		armed := i+1 < len(recs) && recs[i+1].in.Caller == pl0005CallerSlot
		raws := []int{rec.in.Rand[0]}
		if armed {
			raws = append(raws, recs[i+1].in.Rand[0], recs[i+2].in.Rand[0])
		}
		r := replayRNG(t, raws...)
		op := transitionOpening(offense, bundle.GameTypeRegular, armed, r)
		if op.coin != rec.ret {
			t.Fatalf("record %d: coin = %d, capture ret = %d", i, op.coin, rec.ret)
		}
		if armed && (op.slot != recs[i+1].ret || op.roll != recs[i+2].ret) {
			t.Fatalf("record %d: slot,roll = %d,%d, capture ret = %d,%d", i, op.slot, op.roll, recs[i+1].ret, recs[i+2].ret)
		}
		draws := r.Draws()
		if len(draws) != len(raws) {
			t.Fatalf("record %d: %d draws, want %d", i, len(draws), len(raws))
		}
		for j, d := range draws {
			if d.API != "raw" || d.Value != raws[j] {
				t.Fatalf("record %d: draw %d = %s %d, want raw %d", i, j, d.API, d.Value, raws[j])
			}
		}
		if armed && randInt(replayRNG(t, raws[2]), transitionTriggerDenom+1) != recs[i+2].ret {
			offByOne++
		}
	}
	if offByOne == 0 {
		t.Fatalf("no captured roll tells bound %d from a bound one higher", transitionTriggerDenom)
	}
}

// assertPl0009GameStart drives a whole game over the first captured records:
// tip, the game-start handler draw (absent from the capture, so a mid-range raw
// that lands on a slot at once; a raw of 0 lands on none and rolls again), then the
// armed opening and the shot-type re-pick and pick. The replay runs out at the
// pass-target pick.
func assertPl0009GameStart(t *testing.T, recs []pl0009OpeningRec) {
	t.Helper()
	if len(recs) < 6 {
		t.Fatalf("capture holds %d records, want at least 6", len(recs))
	}
	for i, want := range []int{pl0005CallerTip, pl0005CallerCoin, pl0005CallerSlot, pl0005CallerRoll, pl0005CallerRepick} {
		if got := recs[i].in.Caller; got != want {
			t.Fatalf("record %d: caller %#x, want %#x", i, got, want)
		}
	}
	raw := func(i int) int {
		if len(recs[i].in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw, got %d", i, len(recs[i].in.Rand))
		}
		return recs[i].in.Rand[0]
	}
	values := []int{raw(0), (rng.RawMax + 1) / 2, raw(1), raw(2), raw(3), raw(4), raw(5)}

	b := richBundle()
	for i := range b.Players {
		b.Players[i].TransOff = transitionTriggerDenom
	}
	r, err := rng.NewReplay(values)
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	exhausted := drawsUntilExhausted(t, func() { simGame(b, b.Schedule[0], r) })
	assertDrawCallers(t, r.Draws(), []string{
		"sim.randInt", "sim.selectBallHandlerJSB",
		"sim.randInt", "sim.randInt", "sim.randInt", "sim.randInt", "sim.randInt",
	})
	for i, d := range r.Draws() {
		if d.Value != values[i] {
			t.Fatalf("game draw %d = %d, want %d", i, d.Value, values[i])
		}
	}
	if exhausted.Index != len(values) || exhausted.API != "raw" || exhausted.Caller != "sim.selectPassTarget" {
		t.Fatalf("exhausted at draw %d (%s) in %s, want draw %d (raw) in sim.selectPassTarget",
			exhausted.Index, exhausted.API, exhausted.Caller, len(values))
	}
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
