package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0009In is one site-capture input: the site name, the three shot-type
// weights, the raw draws the site consumed in draw order, and (on foul3_roll)
// the block flag, whose low byte is the block check's result.
type pl0009In struct {
	Site      string `json:"site"`
	Weights   []int  `json:"weights"`
	Rand      []int  `json:"rand"`
	BlockFlag int    `json:"block_flag"`
}

// pl0009Out is one site-capture output: the chosen shot type, 1..3.
type pl0009Out struct {
	Type int `json:"type"`
}

func decodePl0009In(t *testing.T, i int, raw json.RawMessage) pl0009In {
	t.Helper()
	var in pl0009In
	if err := json.Unmarshal(raw, &in); err != nil {
		t.Fatalf("record %d: decode in: %v", i, err)
	}
	return in
}

// TestTracePinnedPl0009Pick walks the capture in order. Each repick record and
// the pick record after it form one shot-type pick, replayed through
// selectShotType: the re-pick draw and the pick draw must be the only two raw
// draws, in capture order, and the chosen type must equal the pick record's
// captured type exactly. Each foul3_roll record is the missed-3 foul roll,
// replayed through threePtFoulRoll: its one draw must be the roll's only raw
// draw. Its out carries no roll result, so the walk asserts the draw and counts
// the records whose block flag is set: JSB draws the roll on a blocked miss
// too, which threePtShot matches (TestThreePtBlockedMissRollsFoul). The
// handoff_a and handoff_b records hold draws that sit between picks in the
// stream; the walk checks they carry draws and asserts nothing on their out.
func TestTracePinnedPl0009Pick(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0009.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	// Count the pick and foul3_roll records first, so the walk below must
	// assert every one of them.
	wantPicks, wantFoul3 := 0, 0
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "site", "rand")
		switch decodePl0009In(t, i, rec.In).Site {
		case "pick":
			wantPicks++
		case "foul3_roll":
			wantFoul3++
		}
	}
	if wantPicks == 0 || wantFoul3 == 0 {
		t.Fatalf("capture holds %d pick and %d foul3_roll records; want some of each", wantPicks, wantFoul3)
	}
	picks, foul3, foul3Blocked := 0, 0, 0
	for i := 0; i < len(c.Records); i++ {
		requireKeys(t, i, "in", c.Records[i].In, "site", "rand")
		rec := decodePl0009In(t, i, c.Records[i].In)
		switch rec.Site {
		case "handoff_a", "handoff_b":
			if len(rec.Rand) == 0 {
				t.Fatalf("record %d: %s site holds no draws", i, rec.Site)
			}
			continue
		case "foul3_roll":
			requireKeys(t, i, "in", c.Records[i].In, "block_flag")
			if len(rec.Rand) != 1 {
				t.Fatalf("record %d: foul3_roll holds %d draws, want 1", i, len(rec.Rand))
			}
			r, err := rng.NewReplay(rec.Rand)
			if err != nil {
				t.Fatalf("record %d: replay: %v", i, err)
			}
			threePtFoulRoll(r)
			draws := r.Draws()
			if len(draws) != 1 || draws[0].API != "raw" || draws[0].Value != rec.Rand[0] || draws[0].Caller != "sim.threePtFoulRoll" {
				t.Fatalf("record %d: draws %v, want one raw %d from sim.threePtFoulRoll", i, draws, rec.Rand[0])
			}
			foul3++
			if rec.BlockFlag&0xff != 0 {
				foul3Blocked++
			}
			continue
		case "keep":
			t.Fatalf("record %d: keep site needs a sticky flag the engine lacks; stop and record this blocker", i)
		case "repick":
		default:
			t.Fatalf("record %d: site %q; want repick before a pick", i, rec.Site)
		}
		if i+1 >= len(c.Records) {
			t.Fatalf("record %d: repick is the last record; want a pick after it", i)
		}
		repick := rec
		pk := c.Records[i+1]
		requireKeys(t, i+1, "in", pk.In, "site", "weights", "rand")
		requireKeys(t, i+1, "out", pk.Out, "type")
		pick := decodePl0009In(t, i+1, pk.In)
		var out pl0009Out
		if err := json.Unmarshal(pk.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i+1, err)
		}
		if pick.Site != "pick" {
			t.Fatalf("record %d: site %q after a repick; want pick", i+1, pick.Site)
		}
		if len(repick.Rand) != 1 || len(pick.Rand) != 1 {
			t.Fatalf("records %d,%d: want 1 raw draw per site, got %d and %d", i, i+1, len(repick.Rand), len(pick.Rand))
		}
		if len(pick.Weights) != 3 {
			t.Fatalf("record %d: want 3 weights, got %v", i+1, pick.Weights)
		}
		for _, w := range pick.Weights {
			if w < 1 {
				t.Fatalf("record %d: weight %d below 1 in %v; the engine floors at 1, so stop and record this blocker", i+1, w, pick.Weights)
			}
		}
		if out.Type < 1 || out.Type > 3 {
			t.Fatalf("record %d: captured type %d is outside 1..3", i+1, out.Type)
		}
		handler := onCourt{Player: bundle.Player{OO: pick.Weights[0], DriveOff: pick.Weights[1], PO: pick.Weights[2]}, slot: slotSF}
		defender := onCourt{slot: slotSF}
		r, err := rng.NewReplay([]int{repick.Rand[0], pick.Rand[0]})
		if err != nil {
			t.Fatalf("records %d,%d: replay: %v", i, i+1, err)
		}
		if got := selectShotType(handler, defender, r); int(got)+1 != out.Type {
			t.Fatalf("record %d: weights %v draw %d: selectShotType = type %d, capture type = %d", i+1, pick.Weights, pick.Rand[0], int(got)+1, out.Type)
		}
		draws := r.Draws()
		if len(draws) != 2 || draws[0].API != "raw" || draws[0].Value != repick.Rand[0] ||
			draws[1].API != "raw" || draws[1].Value != pick.Rand[0] {
			t.Fatalf("records %d,%d: draws %v, want raw %d then raw %d", i, i+1, draws, repick.Rand[0], pick.Rand[0])
		}
		picks++
		i++ // the pick record is consumed with its repick
	}
	if picks != wantPicks {
		t.Fatalf("asserted %d pick records, capture holds %d", picks, wantPicks)
	}
	if foul3 != wantFoul3 {
		t.Fatalf("asserted %d foul3_roll records, capture holds %d", foul3, wantFoul3)
	}
	if foul3Blocked == 0 {
		t.Fatal("no foul3_roll record has its block flag set; the blocked case went unchecked")
	}
	t.Logf("asserted %d pick and %d foul3_roll records (%d blocked)", picks, foul3, foul3Blocked)
}
