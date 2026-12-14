package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// statCutLine is the part of a player record the injury stat cut changes: the
// 13 real-life season counts and the eight play ratings.
type statCutLine struct {
	FGM, FGA, FTM, FTA, TGM, TGA, ORB, REB, AST, STL, TVR, BLK, PF int
	OO, DO, PO, TO, OD, DD, PD, TD                                 int
}

func (l statCutLine) player() bundle.Player {
	return bundle.Player{
		RealLifeFGM: l.FGM, RealLifeFGA: l.FGA, RealLifeFTM: l.FTM, RealLifeFTA: l.FTA,
		RealLife3GM: l.TGM, RealLife3GA: l.TGA, RealLifeORB: l.ORB, RealLifeREB: l.REB,
		RealLifeAST: l.AST, RealLifeSTL: l.STL, RealLifeTVR: l.TVR, RealLifeBLK: l.BLK,
		RealLifePF: l.PF,
		OO:         l.OO, DriveOff: l.DO, PO: l.PO, TransOff: l.TO,
		OD: l.OD, DD: l.DD, PD: l.PD, TD: l.TD,
	}
}

func statCutLineOf(p bundle.Player) statCutLine {
	return statCutLine{
		FGM: p.RealLifeFGM, FGA: p.RealLifeFGA, FTM: p.RealLifeFTM, FTA: p.RealLifeFTA,
		TGM: p.RealLife3GM, TGA: p.RealLife3GA, ORB: p.RealLifeORB, REB: p.RealLifeREB,
		AST: p.RealLifeAST, STL: p.RealLifeSTL, TVR: p.RealLifeTVR, BLK: p.RealLifeBLK,
		PF: p.RealLifePF,
		OO: p.OO, DO: p.DriveOff, PO: p.PO, TO: p.TransOff,
		OD: p.OD, DD: p.DD, PD: p.PD, TD: p.TD,
	}
}

// PID 3278 on rec-20261212-1303. Before is his line in the day-89 snapshot
// (.plr offsets 60..108, width 4, and the play ratings at 591..605). After is
// the day-90 snapshot: JSB cut him in game 3 of day 89 and he keeps the cut
// line through day 118. His play ratings do not move.
var (
	pl0011CutBefore = statCutLine{
		FGM: 478, FGA: 966, FTM: 221, FTA: 246, TGM: 49, TGA: 214,
		ORB: 190, REB: 398, AST: 48, STL: 44, TVR: 44, BLK: 8, PF: 128,
		OO: 7, DO: 5, PO: 5, TO: 6, OD: 6, DD: 4, PD: 6, TD: 4,
	}
	pl0011CutAfter = statCutLine{
		FGM: 465, FGA: 960, FTM: 215, FTA: 244, TGM: 47, TGA: 212,
		ORB: 188, REB: 395, AST: 47, STL: 43, TVR: 43, BLK: 7, PF: 127,
		OO: 7, DO: 5, PO: 5, TO: 6, OD: 6, DD: 4, PD: 6, TD: 4,
	}
	// pl0011CutDraws are JSB's ten raw draws at the stat cut (day 89 game 3,
	// in-game indices 903..912 of the recording's replay values): the gate,
	// the keep draw, then one per play rating.
	pl0011CutDraws = []int{91, 10790, 16334, 11370, 27087, 17444, 26890, 23644, 9031, 22289}
)

// pl0011CutSeverity is the injury's severity. Its draw, 11751, lands in the ×9
// band, which reaches severity 8 at most. Severities 6 and 7 cut FGA to 962
// and 961, so only 8 gives the day-90 line.
const pl0011CutSeverity = 8

// TestTracePinnedPl0011StatCutDay89 replays JSB's draws through the cut and
// asserts the day-90 line exactly.
func TestTracePinnedPl0011StatCutDay89(t *testing.T) {
	r := replayRNG(t, pl0011CutDraws...)
	p := pl0011CutBefore.player()
	if got := injuryStatLossDraws(r, pl0011CutSeverity, &p); got != len(pl0011CutDraws) {
		t.Fatalf("draws = %d, want %d", got, len(pl0011CutDraws))
	}
	if got := statCutLineOf(p); got != pl0011CutAfter {
		t.Errorf("cut line\n got %+v\nwant %+v", got, pl0011CutAfter)
	}
	for i, d := range r.Draws() {
		if d.Caller != "sim.injuryStatLossDraws" {
			t.Errorf("draw %d caller = %q, want sim.injuryStatLossDraws", i, d.Caller)
		}
	}
}

// TestTracePinnedPl0011StatCutBoundaries pins the routine's edges: a rating of
// 1 never drops, severity 5 takes no draw, and severity 120 acts as 99.
func TestTracePinnedPl0011StatCutBoundaries(t *testing.T) {
	// Gate 0 passes. Keep draw 32767 at severity 99 gives keep ≈ 0.802, and
	// every rating draw of 32767 is above it.
	allDrop := []int{0, 32767, 32767, 32767, 32767, 32767, 32767, 32767, 32767, 32767}

	t.Run("rating 1 never drops", func(t *testing.T) {
		p := statCutLine{OO: 1, DO: 2, PO: 1, TO: 9, OD: 1, DD: 3, PD: 1, TD: 2}.player()
		injuryStatLossDraws(replayRNG(t, allDrop...), 99, &p)
		got := statCutLineOf(p)
		want := statCutLine{OO: 1, DO: 1, PO: 1, TO: 8, OD: 1, DD: 2, PD: 1, TD: 1}
		if got != want {
			t.Errorf("ratings\n got %+v\nwant %+v", got, want)
		}
	})

	t.Run("severity 5 applies nothing", func(t *testing.T) {
		r := replayRNG(t, allDrop...)
		p := pl0011CutBefore.player()
		if got := injuryStatLossDraws(r, 5, &p); got != 0 || len(r.Draws()) != 0 {
			t.Fatalf("draws = %d (log %d), want 0", got, len(r.Draws()))
		}
		if got := statCutLineOf(p); got != pl0011CutBefore {
			t.Errorf("line changed: %+v", got)
		}
	})

	t.Run("severity 120 acts as 99", func(t *testing.T) {
		at := func(severity int, draws []int) (int, statCutLine) {
			p := pl0011CutBefore.player()
			n := injuryStatLossDraws(replayRNG(t, draws...), severity, &p)
			return n, statCutLineOf(p)
		}
		// A gate draw of 32700 (u ≈ 0.998) fails 0.99² but would pass 1.2².
		if n, line := at(120, []int{32700}); n != 1 || line != pl0011CutBefore {
			t.Errorf("gate 32700 at severity 120: draws %d, line %+v; want 1 draw and no cut", n, line)
		}
		n99, line99 := at(99, allDrop)
		n120, line120 := at(120, allDrop)
		if n99 != n120 || line99 != line120 {
			t.Errorf("severity 120 = %d %+v, severity 99 = %d %+v", n120, line120, n99, line99)
		}
	})
}

// TestTracePinnedPl0011StatCutCapture ties the pl-0011 capture to the cut.
// Every record whose lineup holds PID 3278 reads his DB0 as his 3GA over MIN
// times 48 on the line before the cut (214 over 1518 minutes), so the capture
// predates day 89. The cut moves that rate, which is why a replay day after the
// cut must read the cut line.
func TestTracePinnedPl0011StatCutCapture(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0011.jsonl")
	const minutes = 1518
	before := float64(pl0011CutBefore.TGA) / minutes * 48.0
	after := float64(pl0011CutAfter.TGA) / minutes * 48.0
	if before == after {
		t.Fatal("the cut leaves DB0 alone")
	}
	type lineupPlayer struct {
		PID int     `json:"pid"`
		DB0 float64 `json:"db0"`
	}
	seen := 0
	for i, rec := range c.Records {
		var in struct {
			Lineup []lineupPlayer `json:"lineup_players"`
		}
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		for _, p := range in.Lineup {
			if p.PID != 3278 {
				continue
			}
			seen++ // one more PID 3278 lineup row checked
			if p.DB0 != before {
				t.Errorf("record %d: PID 3278 DB0 = %v, want %v", i, p.DB0, before)
			}
		}
	}
	if seen == 0 {
		t.Error("no capture record lists PID 3278; the stat cut went unchecked")
	}
}
