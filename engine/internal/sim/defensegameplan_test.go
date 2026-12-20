package sim

import (
	"reflect"
	"slices"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// dieRaw returns a raw draw that makes randInt(r, die) give face.
func dieRaw(face, die int) int { return ((face-1)*(rng.RawMax+1) + (rng.RawMax+1)/2) / die }

// TestDefenseGamePlanSettings works each setting by hand. The pl-0050 capture
// holds no setting other than a defensive intensity of 1, so these cases guard
// the other branches against a later edit. They are not JSB output.
func TestDefenseGamePlanSettings(t *testing.T) {
	const half = (rng.RawMax + 1) / 2 // scales to exactly 0.5, the losing side of the coin
	four := func(td, b, c, d int) []int { return []int{dieRaw(td, 4), dieRaw(b, 8), dieRaw(c, 8), dieRaw(d, 8)} }
	cases := []struct {
		name           string
		df, oi, di     int
		raws           []int
		od, dd, pd, td int // change from the starting ratings
	}{
		{"all zero", 0, 0, 0, nil, 0, 0, 0, 0},
		{"unknown focus", 4, 0, 0, nil, 0, 0, 0, 0},
		{"outside, coin low", 1, 0, 0, []int{half}, 1, -1, 0, 0},
		{"outside, coin high", 1, 0, 0, []int{half + 1}, 1, 0, -1, 0},
		{"drive, coin low", 2, 0, 0, []int{half}, -1, 1, 0, 0},
		{"drive, coin high", 2, 0, 0, []int{half + 1}, 0, 1, -1, 0},
		{"post, coin low", 3, 0, 0, []int{half}, 0, -1, 1, 0},
		{"post, coin high", 3, 0, 0, []int{half + 1}, -1, 0, 1, 0},
		// Defensive intensity rolls transition, drive, outside, post.
		{"di +2, at the edge", 0, 0, 2, four(2, 2, 2, 2), -1, -1, -1, -1},
		{"di +2, past the edge", 0, 0, 2, four(3, 3, 3, 3), 0, 0, 0, 0},
		{"di +2, drive only", 0, 0, 2, four(3, 2, 3, 3), 0, -1, 0, 0},
		{"di +2, outside only", 0, 0, 2, four(3, 3, 2, 3), -1, 0, 0, 0},
		{"di -2, at the edge", 0, 0, -2, four(3, 7, 7, 7), 1, 1, 1, 1},
		{"di -2, short of the edge", 0, 0, -2, four(2, 6, 6, 6), 0, 0, 0, 0},
		{"di -2, post only", 0, 0, -2, four(2, 6, 6, 7), 0, 0, 1, 0},
		// Offensive intensity rolls transition, outside, post, drive.
		{"oi +1, at the edge", 0, 1, 0, four(1, 1, 1, 1), 1, 1, 1, 1},
		{"oi +1, past the edge", 0, 1, 0, four(2, 2, 2, 2), 0, 0, 0, 0},
		{"oi +1, outside only", 0, 1, 0, four(2, 1, 2, 2), 1, 0, 0, 0},
		{"oi +1, post only", 0, 1, 0, four(2, 2, 1, 2), 0, 0, 1, 0},
		{"oi +1, drive only", 0, 1, 0, four(2, 2, 2, 1), 0, 1, 0, 0},
		{"oi -2 does nothing", 0, -2, 0, nil, 0, 0, 0, 0},
		// Focus first, then defensive intensity, then offensive intensity.
		{"all three", 1, 1, 2, slices.Concat([]int{half}, four(1, 8, 8, 8), four(4, 8, 1, 8)), 1, -1, 1, -1},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r, err := rng.NewReplay(c.raws)
			if err != nil {
				t.Fatal(err)
			}
			p := bundle.Player{OD: 5, DD: 5, PD: 5, TD: 5, DCDf: c.df, DCOi: c.oi, DCDi: c.di}
			got := defenseGamePlan(onCourt{Player: p}, r)
			want := [4]int{5 + c.od, 5 + c.dd, 5 + c.pd, 5 + c.td}
			if g := [4]int{got.OD, got.DD, got.PD, got.TD}; g != want {
				t.Errorf("OD DD PD TD = %v, want %v", g, want)
			}
			if n := len(r.Draws()); n != len(c.raws) {
				t.Errorf("took %d draws, want %d", n, len(c.raws))
			}
		})
	}
}

// TestDefenseGamePlanLive runs both possession paths with every defender's
// offensive intensity at 8, which always adds 1 to all four ratings and takes
// four draws. The four draws must follow each outcome pick. With those draws
// removed and the ratings raised by hand, the possession must play out the
// same, which shows the net advantage reads the moved ratings.
func TestDefenseGamePlanLive(t *testing.T) {
	const draws = 4
	paths := []struct {
		name string
		run  func(gs *gameState, offense, defense *teamState)
	}{
		{"half court", func(gs *gameState, o, d *teamState) { possession(gs, o, d, 0, possNormal) }},
		{"fast break", func(gs *gameState, o, d *teamState) { gs.runTransitionPossession(o, d, 0, o.players[0]) }},
	}
	for _, p := range paths {
		t.Run(p.name, func(t *testing.T) {
			run := func(values []int, setting, raise int) (*gameState, []rng.Draw) {
				r, err := rng.NewReplay(values)
				if err != nil {
					t.Fatal(err)
				}
				offense, defense := twoTeams()
				for i := range defense.players {
					d := &defense.players[i]
					d.DCOi = setting
					d.OD, d.DD, d.PD, d.TD = d.OD+raise, d.DD+raise, d.PD+raise, d.TD+raise
				}
				gs := &gameState{rng: r, period: 1, clock: 500, accum: &FreezeAccum{}}
				p.run(gs, offense, defense)
				return gs, r.Draws()
			}
			moved := 0
			for seed := uint64(1); seed <= 200; seed++ {
				src := rng.New(seed)
				values := make([]int, 4000)
				for i := range values {
					values[i] = src.Raw()
				}
				planned, log := run(values, 8, 0)

				var rest []int
				sinceOutcome, plans := -1, 0
				for i, d := range log {
					picking := slices.Contains(d.Chain, "sim.selectOutcome")
					if !slices.Contains(d.Chain, "sim.defenseGamePlan") {
						if sinceOutcome >= 0 && sinceOutcome < draws && !picking {
							t.Fatalf("seed %d draw %d: %s came before the game plan's draws", seed, i, d.Chain)
						}
						rest = append(rest, d.Value)
						sinceOutcome = -1
						if picking {
							sinceOutcome = 0
						}
						continue
					}
					if sinceOutcome < 0 || sinceOutcome >= draws {
						t.Fatalf("seed %d draw %d: a game plan draw outside the four after an outcome pick", seed, i)
					}
					sinceOutcome++
					plans++
				}
				if plans == 0 {
					t.Fatalf("seed %d: the game plan took no draw", seed)
				}

				raised, _ := run(append(rest, values...), 0, 1)
				if !reflect.DeepEqual(planned.events, raised.events) || planned.accum.makeSum != raised.accum.makeSum {
					t.Fatalf("seed %d: the game plan and ratings raised by hand play out differently", seed)
				}
				if plain, _ := run(append(rest, values...), 0, 0); plain.accum.makeSum != raised.accum.makeSum {
					moved++
				}
			}
			if moved == 0 {
				t.Error("raising the defense ratings never moved the make value, so the check proves nothing")
			}
		})
	}
}
