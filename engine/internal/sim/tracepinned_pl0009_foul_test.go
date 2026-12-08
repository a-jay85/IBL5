package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// TestTracePinnedPl0009FoulDrawSite pins the shooting-foul draw that the week
// replay of rec-20261203-0613 reaches at day 1, game 0, draw 76. For every
// combination of the and-one, 3pt and forced flags, resolveFoulAt must take
// its first draw as a raw draw from sim.shootingFoulDraw (FUN_0047f5a0), and no
// draw may come straight from resolveFoulAt, whose DrawSites key is gone.
func TestTracePinnedPl0009FoulDrawSite(t *testing.T) {
	values := make([]int, 64)
	for i := range values {
		values[i] = (i*7919 + 101) % (rng.RawMax + 1)
	}
	for _, andOne := range []bool{false, true} {
		for _, threePt := range []bool{false, true} {
			for _, forced := range []bool{false, true} {
				r, err := rng.NewReplay(values)
				if err != nil {
					t.Fatal(err)
				}
				offense, defense := twoTeams()
				gs := &gameState{rng: r, period: 1, clock: 500}
				gs.resolveFoulAt(offense, defense, offense.players[0], defense.players[0], 2, andOne, threePt, forced, 0, result.FoulSiteUnknown)
				d := r.Draws()
				if len(d) == 0 {
					t.Fatalf("andOne=%v threePt=%v forced=%v: no draw taken", andOne, threePt, forced)
				}
				if got := d[0]; got.API != "raw" || got.Value != values[0] || got.Caller != "sim.shootingFoulDraw" || DrawSites[got.Caller] != "FUN_0047f5a0" {
					t.Fatalf("andOne=%v threePt=%v forced=%v: first draw = %+v, want raw %d from sim.shootingFoulDraw (FUN_0047f5a0)", andOne, threePt, forced, got, values[0])
				}
				for j, dr := range d {
					if dr.Caller == "sim.(*gameState).resolveFoulAt" {
						t.Fatalf("andOne=%v threePt=%v forced=%v: draw %d comes straight from resolveFoulAt", andOne, threePt, forced, j)
					}
				}
			}
		}
	}
}

// TestShootingFoulDrawScalesRaw pins the scaling: raw × 1/32768 must sit
// strictly above the 0.5 cut for a shooting foul. 16384/32768 is exactly 0.5
// and so not a shooting foul; 16385/32768 is.
func TestShootingFoulDrawScalesRaw(t *testing.T) {
	for _, tc := range []struct {
		raw  int
		want bool
	}{{0, false}, {16384, false}, {16385, true}, {rng.RawMax, true}} {
		r, err := rng.NewReplay([]int{tc.raw})
		if err != nil {
			t.Fatal(err)
		}
		if got := isShootingFoul(shootingFoulDraw(r), false, false, false); got != tc.want {
			t.Errorf("raw %d: shooting %v, want %v", tc.raw, got, tc.want)
		}
	}
}
