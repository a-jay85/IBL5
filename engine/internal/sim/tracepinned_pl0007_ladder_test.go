package sim

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0007LadderIn is the part of a pl-0007 capture input the ladder build
// reads.
type pl0007LadderIn struct {
	Mode *int `json:"mode_16ea8"`
	Src  []struct {
		Team int    `json:"team"`
		Slot int    `json:"slot"`
		PID  int    `json:"pid"`
		W    [5]int `json:"w"`
	} `json:"ladder_src"`
	Pos []struct {
		Team int    `json:"team"`
		Slot int    `json:"slot"`
		PID  int    `json:"pid"`
		Pos  string `json:"pos"`
		Name string `json:"pos_e8"`
	} `json:"pos_text"`
	Teams []struct {
		Team    int `json:"team"`
		Players []struct {
			PID int                `json:"pid"`
			F   map[string]float64 `json:"f"`
		} `json:"players"`
	} `json:"teams"`
}

// pl0007LadderPlayer is one player block of a pl-0007 capture output.
type pl0007LadderPlayer struct {
	PID int                `json:"pid"`
	C   map[string]float64 `json:"c"`
}

// pl0007LadderOut is the part of a pl-0007 capture output the test reads.
type pl0007LadderOut struct {
	Ladder []struct {
		Team    int          `json:"team"`
		Slot    int          `json:"slot"`
		Entries [][4]float64 `json:"entries"`
	} `json:"ladder"`
	Players   []pl0007LadderPlayer `json:"players"`
	PlayersT2 []pl0007LadderPlayer `json:"players_t2"`
}

// pl0007LadderInput builds the ladder input of one capture record. The
// composite D58 comes from the record's output, since FUN_004cfa50 writes it
// before the ladder build and the engine does not port that write yet. No
// capture logs the rating the build reads when the mode word is not 1, so
// AltRating is NaN: a read of it would fail every comparison.
func pl0007LadderInput(t *testing.T, ri int, in pl0007LadderIn, out pl0007LadderOut) *ladderInput {
	t.Helper()
	if in.Mode == nil {
		t.Fatalf("record %d: capture lacks mode_16ea8", ri)
	}
	rating := map[int]float64{}
	for _, tm := range in.Teams {
		for _, p := range tm.Players {
			if v, ok := p.F["d540"]; ok {
				rating[p.PID] = v
			}
		}
	}
	composite := map[int]float64{}
	for _, p := range append(append([]pl0007LadderPlayer(nil), out.Players...), out.PlayersT2...) {
		if v, ok := p.C["dd58"]; ok {
			composite[p.PID] = v
		}
	}
	type key struct{ team, slot int }
	pos := map[key]int{}
	for i, p := range in.Pos {
		pos[key{p.Team, p.Slot}] = i
	}
	li := &ladderInput{Mode: *in.Mode}
	for _, s := range in.Src {
		if s.Team < 1 || s.Team > 2 {
			t.Fatalf("record %d: ladder_src team %d", ri, s.Team)
		}
		pi, ok := pos[key{s.Team, s.Slot}]
		if !ok || in.Pos[pi].PID != s.PID {
			t.Fatalf("record %d: team %d slot %d has no matching pos_text line", ri, s.Team, s.Slot)
		}
		pt := in.Pos[pi]
		p := ladderPlayer{PID: s.PID, Named: pt.Name != "", Pos: pt.Pos, Depth: s.W, AltRating: math.NaN()}
		if p.Named && s.Slot <= ladderRankedLines {
			r, ok := rating[s.PID]
			if !ok {
				t.Fatalf("record %d: pid %d has no d540", ri, s.PID)
			}
			c, ok := composite[s.PID]
			if !ok {
				t.Fatalf("record %d: pid %d has no dd58", ri, s.PID)
			}
			p.Rating, p.Composite = r, c
		}
		team := li.Teams[s.Team-1]
		if s.Slot != len(team)+1 {
			t.Fatalf("record %d: team %d slot %d out of order", ri, s.Team, s.Slot)
		}
		li.Teams[s.Team-1] = append(team, p)
	}
	return li
}

// TestTracePinnedPl0007Ladder pins the pre-game substitution ladder that
// FUN_004cfa50 builds to capture pl-0007 (rec-20261208-1240). For every
// record, buildSubLadder must reproduce all ten entries of every team 1..2
// and slot 1..5 record exactly: the candidate, both doubles bit for bit, and
// the flag. It also keeps the ladder on the game state.
func TestTracePinnedPl0007Ladder(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0007.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for ri, rec := range c.Records {
		var in pl0007LadderIn
		var out pl0007LadderOut
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", ri, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", ri, err)
		}
		gs := &gameState{}
		got := gs.buildSubLadder(pl0007LadderInput(t, ri, in, out))
		if gs.subLadder != got {
			t.Fatalf("record %d: the game state does not hold the built ladder", ri)
		}
		seen := map[int]bool{}
		for _, lr := range out.Ladder {
			if lr.Team < 1 || lr.Team > 2 || lr.Slot < 1 || lr.Slot > 5 {
				t.Fatalf("record %d: ladder record team %d slot %d", ri, lr.Team, lr.Slot)
			}
			if len(lr.Entries) != ladderEntries {
				t.Fatalf("record %d: team %d slot %d has %d entries", ri, lr.Team, lr.Slot, len(lr.Entries))
			}
			seen[6*lr.Team+lr.Slot] = true
			g := got.at(lr.Team, lr.Slot)
			for e, w := range lr.Entries {
				wantFlag := w[3] != 0
				if g[e].Cand != int(w[0]) ||
					math.Float64bits(g[e].Min) != math.Float64bits(w[1]) ||
					math.Float64bits(g[e].Score) != math.Float64bits(w[2]) ||
					g[e].Flag != wantFlag {
					t.Errorf("record %d: team %d slot %d entry %d = %+v, want [%v %v %v %v]",
						ri, lr.Team, lr.Slot, e, g[e], w[0], w[1], w[2], w[3])
				}
			}
		}
		if len(seen) != 10 {
			t.Fatalf("record %d: capture holds %d ladder records, want 10", ri, len(seen))
		}
	}
}
