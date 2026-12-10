package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Capture caller ids for the two draws of the code-4 turnover path.
const (
	pl0025OffFoulCaller = 5089189 // offensive-foul draw, scale 1.0
	pl0025StealCaller   = 5125000 // steal roll, scale = the offense's turnover pool
)

// pl0025TextPad stands in for the three steal-text draws a steal adds.
var pl0025TextPad = []int{0, 0, 0}

// pl0025SweepDraws is the fewest draws one substitution sweep takes at the
// replay's game time (period 1, clock 500), which sits outside the mid-game
// window.
const pl0025SweepDraws = subSweepSlots * subSweepSlotRolls

// pl0025SweepPad is enough zero draws for two sweeps however many each takes.
const pl0025SweepPad = 400

type pl0025TurnoverIn struct {
	Caller int     `json:"caller"`
	Param  float64 `json:"param"`
	Rand   []int   `json:"rand"`
}

type pl0025TurnoverOut struct {
	Value float64 `json:"value"`
}

// TestTracePinnedPl0025TurnoverDraws holds every capture record to one raw
// draw whose scaled value equals the capture's out.value. It then pins the turnover path's draw
// order: JSB draws the offensive-foul roll and, only when no offensive foul
// fires, the steal roll right after it, with no draw between them. Every
// offensive-foul record replays through resolveTurnoverPath, which must make
// exactly those draws, raw, with the captured values.
func TestTracePinnedPl0025TurnoverDraws(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	ins := make([]pl0025TurnoverIn, len(c.Records))
	outs := make([]pl0025TurnoverOut, len(c.Records))
	for i, rec := range c.Records {
		if err := json.Unmarshal(rec.In, &ins[i]); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &outs[i]); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(ins[i].Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(ins[i].Rand))
		}
		r, err := rng.NewReplay(ins[i].Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if got := r.Raw(); got != ins[i].Rand[0] {
			t.Fatalf("record %d: raw draw %d, input rand %d", i, got, ins[i].Rand[0])
		}
		if got := pl0025Scaled(pl0025In{Param: ins[i].Param, Rand: ins[i].Rand}); got != outs[i].Value {
			t.Fatalf("record %d: scaled draw %v, capture value %v", i, got, outs[i].Value)
		}
	}

	var fouls, steals, stolen int
	for i, in := range ins {
		if in.Caller != pl0025OffFoulCaller {
			continue
		}
		if i+1 >= len(ins) {
			t.Fatalf("record %d: offensive-foul draw ends the capture", i)
		}
		if in.Param != 1 {
			t.Fatalf("record %d: offensive-foul scale %v, want 1", i, in.Param)
		}
		fires := float64(in.Rand[0])*(1.0/(rng.RawMax+1)) < offensiveFoulOnTurnover
		next := ins[i+1]
		if fires == (next.Caller == pl0025StealCaller) {
			t.Fatalf("record %d: offensive foul fires=%v, next caller %d", i, fires, next.Caller)
		}

		raws := []int{in.Rand[0]}
		if !fires {
			raws = append(raws, next.Rand[0])
			steals++
		} else {
			fouls++
		}
		off, def := stealLineups(40, 30)
		// A steal adds the three play-by-play draws of stealTextDraws after
		// the steal roll. An offensive foul adds two substitution sweeps and a
		// plain turnover adds one. pl-0025 logs none of them, so the replay
		// pads them.
		pathDraws := len(raws)
		pad := append(append([]int(nil), pl0025TextPad...), make([]int, pl0025SweepPad)...)
		r, err := rng.NewReplay(append(append([]int(nil), raws...), pad...))
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		gs := withLiveSweep(&gameState{rng: r, period: 1, clock: 500}, off, def)
		bh := off.players[0]
		stole := gs.resolveTurnoverPath(off, def, bh, outcomeTurnover)
		want, tail, sweeps := pathDraws, "sim.subSweepRoll", 0
		switch {
		case stole:
			want += len(pl0025TextPad)
			tail = "sim.stealTextDraws"
			stolen++
		case fires:
			sweeps = 2
		default:
			sweeps = 1
		}
		d := r.Draws()
		if sweeps == 0 && len(d) != want || sweeps > 0 && len(d) < want+sweeps*pl0025SweepDraws {
			t.Fatalf("record %d: turnover path made %d draws, want %d plus %d sweeps", i, len(d), want, sweeps)
		}
		if off.sweeps != sweeps || def.sweeps != sweeps {
			t.Fatalf("record %d: %d and %d sweeps, want %d", i, off.sweeps, def.sweeps, sweeps)
		}
		for k, dr := range d {
			if k < pathDraws {
				if dr.API != "raw" || dr.Value != raws[k] || dr.Caller != "sim.(*gameState).resolveTurnoverPath" {
					t.Fatalf("record %d: draw %d = %+v, want raw %d from resolveTurnoverPath", i, k, dr, raws[k])
				}
				continue
			}
			if dr.API != "raw" || dr.Caller != tail {
				t.Fatalf("record %d: draw %d = %+v, want a raw draw from %s", i, k, dr, tail)
			}
		}
		if fires != (off.fouls[bh.PID] == 1) || off.teamFouls != 0 {
			t.Fatalf("record %d: offensive foul fires=%v, handler fouls %d, offense team fouls %d", i, fires, off.fouls[bh.PID], off.teamFouls)
		}
	}
	if fouls == 0 || steals == 0 {
		t.Fatalf("capture must hold both turnover branches, got %d offensive fouls and %d steal rolls", fouls, steals)
	}
	if stolen == 0 {
		t.Fatal("no steal roll credited a steal, so the steal-text draws went unchecked")
	}
}
