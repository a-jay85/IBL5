package backup

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0011SelectorIn is the part of a play-outcome selector (FUN_004e1ba0)
// capture input this test reads: the ball handler's record index and the
// matchup quality the selector got.
type pl0011SelectorIn struct {
	Handler int     `json:"handler"`
	NetAdv  float64 `json:"net_adv"`
}

// pl0011MatchupDef is one lineup slot of a matchupQuality (FUN_004e3860)
// capture input: the player's record index and the +0xDC8 value it read.
type pl0011MatchupDef struct {
	Idx  int     `json:"idx"`
	FDC8 float64 `json:"fdc8"`
}

type pl0011MatchupIn struct {
	BH  int                `json:"bh"`
	Def []pl0011MatchupDef `json:"def"`
}

type pl0011MatchupOut struct {
	Result float64 `json:"result"`
}

// pl0011LiveDefAST48 builds every pl-0007 player's bundle DefAST48 the live
// way: the .plr line from the builder capture's input, firstPass on that
// game's league table, then applyFirstPass, the copy ToBundle runs. It is
// keyed by the JSB record index the other captures use.
func pl0011LiveDefAST48(t *testing.T) map[int]float64 {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0007.jsonl")
	live := map[int]float64{}
	for ri, rec := range c.Records {
		var in pl0007In
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("pl-0007 record %d: decode in: %v", ri, err)
		}
		lr := &bundle.LeagueRate48{PF: in.League.PF48, TOV: in.League.TOV48, FTA: in.League.FTA48}
		for _, tm := range in.Teams {
			for _, cp := range tm.Players {
				l, err := pl0007Line(cp.F)
				if err != nil {
					t.Fatalf("pl-0007 record %d pid %d: %v", ri, cp.PID, err)
				}
				p := PlrPlayer{
					PID: cp.PID, Confidence: l.Confidence, Conditioning: l.Conditioning,
					RealLifeGP: l.GP, RealLifeMIN: l.MIN,
					RealLifeFGM: l.FGM, RealLifeFGA: l.FGA, RealLifeFTM: l.FTM, RealLifeFTA: l.FTA,
					RealLife3GM: l.TGM, RealLife3GA: l.TGA, RealLifeORB: l.ORB, RealLifeREB: l.REB,
					RealLifeAST: l.AST, RealLifeSTL: l.STL, RealLifeTVR: l.TOV, RealLifeBLK: l.BLK, RealLifePF: l.PF,
				}
				first, ok := firstPass(p, lr, in.League.SeasonLen)
				if !ok {
					continue
				}
				var bp bundle.Player
				applyFirstPass(&bp, first)
				if prev, seen := live[cp.PID]; seen && math.Float64bits(prev) != math.Float64bits(bp.DefAST48) {
					t.Fatalf("pl-0007 record %d pid %d: DefAST48 %.17g, an earlier game built %.17g", ri, cp.PID, bp.DefAST48, prev)
				}
				live[cp.PID] = bp.DefAST48
			}
		}
	}
	return live
}

// TestTracePinnedPl0011LiveMatchupDefAST48 pins the bundle DefAST48 that the
// selector's matchup quality reads. Each pl-0011 record carries the matchup
// quality it got (net_adv) but not the lineup behind it, so the test joins the
// record to the pl-0016 matchupQuality call with the same ball handler and the
// same result, bit for bit. That call lists the lineup and the +0xDC8 value it
// read for each slot. The bundle DefAST48 built live from the pl-0007 inputs
// must equal every one of them exactly.
//
// The test also checks every pl-0016 call, joined or not. pl-0011 does not
// carry the lineup's players, their energy or the defenders, so the and-one
// (w3) and foul/turnover (w4) weights cannot be rebuilt live from it; the
// selector test in internal/sim pins them from the captured weights.
func TestTracePinnedPl0011LiveMatchupDefAST48(t *testing.T) {
	live := pl0011LiveDefAST48(t)

	mqCalls := jsbtrace.MustLoad(t, "pl-0016.jsonl")
	type key struct {
		bh  int
		res uint64
	}
	byResult := map[key][]pl0011MatchupIn{}
	slots := 0
	for ri, rec := range mqCalls.Records {
		var in pl0011MatchupIn
		var out pl0011MatchupOut
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("pl-0016 record %d: decode in: %v", ri, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("pl-0016 record %d: decode out: %v", ri, err)
		}
		if len(in.Def) != 5 {
			t.Fatalf("pl-0016 record %d: %d lineup slots, want 5", ri, len(in.Def))
		}
		for _, d := range in.Def {
			got, ok := live[d.Idx]
			if !ok {
				t.Fatalf("pl-0016 record %d: idx %d has no pl-0007 input", ri, d.Idx)
			}
			if math.Float64bits(got) != math.Float64bits(d.FDC8) {
				t.Fatalf("pl-0016 record %d idx %d: DefAST48 %.17g, capture fdc8 %.17g", ri, d.Idx, got, d.FDC8)
			}
			slots++
		}
		k := key{in.BH, math.Float64bits(out.Result)}
		byResult[k] = append(byResult[k], in)
	}

	sel := jsbtrace.MustLoad(t, "pl-0011.jsonl")
	checked := 0
	for ri, rec := range sel.Records {
		var in pl0011SelectorIn
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("pl-0011 record %d: decode in: %v", ri, err)
		}
		calls, ok := byResult[key{in.Handler, math.Float64bits(in.NetAdv)}]
		if !ok {
			continue
		}
		for _, call := range calls {
			for _, d := range call.Def {
				if got := live[d.Idx]; math.Float64bits(got) != math.Float64bits(d.FDC8) {
					t.Fatalf("pl-0011 record %d idx %d: DefAST48 %.17g, capture fdc8 %.17g", ri, d.Idx, got, d.FDC8)
				}
			}
		}
		checked++ // one more pl-0011 record joined and checked
	}

	if slots != 5*len(mqCalls.Records) || checked == 0 {
		t.Fatalf("checked %d pl-0016 slots of %d and %d pl-0011 records; want every slot and at least one record", slots, 5*len(mqCalls.Records), checked)
	}
	t.Logf("pinned DefAST48 on %d pl-0016 slots; %d of %d pl-0011 records joined", slots, checked, len(sel.Records))
}
