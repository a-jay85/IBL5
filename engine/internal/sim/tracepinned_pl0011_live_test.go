package sim

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0011LiveIn is the part of a pl-0011 input the live 2pt check reads: the
// handler's record number and the selector's four band weights.
type pl0011LiveIn struct {
	Handler     int        `json:"handler"`
	BandWeights [4]float64 `json:"band_weights"`
}

// pl0007LiveOut is the part of a pl-0007 output the live 2pt check reads:
// each player's composite block after FUN_004cfa50, keyed "d" plus offset.
type pl0007LiveOut struct {
	Players []struct {
		PID int                `json:"pid"`
		C   map[string]float64 `json:"c"`
	} `json:"players"`
	PlayersT2 []struct {
		PID int                `json:"pid"`
		C   map[string]float64 `json:"c"`
	} `json:"players_t2"`
}

// pl0007Games returns, for each pl-0007 record in capture order, the
// composite block of every player FUN_004cfa50 built for that game. Both of a
// record's player lists must be non-empty, and the game map must hold one entry
// per listed player.
func pl0007Games(t *testing.T) []map[int]map[string]float64 {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0007.jsonl")
	games := make([]map[int]map[string]float64, 0, len(c.Records))
	for ri, rec := range c.Records {
		var out pl0007LiveOut
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("pl-0007 record %d: decode out: %v", ri, err)
		}
		g := map[int]map[string]float64{}
		for _, p := range out.Players {
			g[p.PID] = p.C
		}
		for _, p := range out.PlayersT2 {
			g[p.PID] = p.C
		}
		if len(out.Players) == 0 || len(out.PlayersT2) == 0 || len(g) != len(out.Players)+len(out.PlayersT2) {
			t.Fatalf("pl-0007 record %d: game map holds %d players, lists hold %d and %d",
				ri, len(g), len(out.Players), len(out.PlayersT2))
		}
		games = append(games, g)
	}
	return games
}

// TestTracePinnedPl0011LiveTwoPtWeight builds the selector's 2pt weight the
// live way and checks it against the captured band_weights[0] bit for bit.
// The handler's bundle player carries the composites ToBundle copies from
// firstPass (TestTracePinnedPl0007BundleTwoPtBase pins those against the
// builder capture), and playBuckets runs on it with the home and the away
// HCA delta. Both must return JSB's 2pt weight, because FUN_004e1ba0's HCA
// block moves only codes 3 and 4.
//
// pl-0011's input does not carry the handler's composites, so the test joins
// each record to the pl-0007 game that built them. pl-0007 holds the first 7
// games of the run. Records walk forward through those games in capture
// order: a handler absent from the current game moves the join to the next
// game that holds it. A record past the seventh game would have no builder
// capture. Every record that joins is checked bit-exact. Every pl-0011 record
// joins one of those games, so the test requires all of them: a smaller count
// means the join broke.
func TestTracePinnedPl0011LiveTwoPtWeight(t *testing.T) {
	games := pl0007Games(t)
	c := jsbtrace.MustLoad(t, "pl-0011.jsonl")
	defenders := fiveStarters(7)
	g, checked := 0, 0
	for ri, rec := range c.Records {
		var in pl0011LiveIn
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", ri, err)
		}
		for g < len(games) && games[g][in.Handler] == nil {
			g++
		}
		if g == len(games) {
			break
		}
		comp := games[g][in.Handler]
		p := mkPlayer(in.Handler, 3, slotPG, 48)
		p.Composites = true
		p.D70, p.DB8, p.D78, p.D90 = comp["dd70"], comp["ddb8"], comp["dd78"], comp["dd90"]
		bh := oc(slotPG, p)
		offense := &teamState{players: []onCourt{bh, bh, bh, bh, bh}}
		defense := &teamState{players: defenders}
		for _, home := range []bool{true, false} {
			hca := hcaDelta(bundle.GameTypeRegular, home)
			gs := &gameState{rng: rng.New(uint64(ri))}
			twoPtW, _, _, _ := gs.playBuckets(bh, offense, defense, hca, hca*hcaSite2BasisScale, 0, true, true)
			if math.Float64bits(twoPtW) != math.Float64bits(in.BandWeights[0]) {
				t.Fatalf("record %d handler %d (game %d, home=%v): 2pt weight %.17g, capture %.17g",
					ri, in.Handler, g, home, twoPtW, in.BandWeights[0])
			}
		}
		checked++ // one more pl-0011 record joined and checked
	}
	if checked == 0 || checked != len(c.Records) {
		t.Fatalf("joined only %d of %d pl-0011 records; the join ended at pl-0007 game %d of %d", checked, len(c.Records), g, len(games))
	}
	t.Logf("checked the live 2pt weight on %d of %d records; the join ended at pl-0007 game %d of %d", checked, len(c.Records), g, len(games))
}
