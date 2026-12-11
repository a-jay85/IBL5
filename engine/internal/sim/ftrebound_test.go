package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// ftRaw returns a replay stream for free throws: per attempt, a make roll of
// raw 0 (randInt(1000) = 1, a make) or raw 32767 (randInt(1000) = 1000, a
// miss), then the two play-by-play draws.
func ftRaw(makes ...bool) []int {
	var v []int
	for _, m := range makes {
		roll := rng.RawMax
		if m {
			roll = 0
		}
		v = append(v, roll, 100, 200)
	}
	return v
}

// TestShootFreeThrowsLastMissed checks the flag that sends a free-throw trip
// to the rebound: only a missed LAST attempt sets it, so a miss then a make
// does not, and a make then a miss does.
func TestShootFreeThrowsLastMissed(t *testing.T) {
	shooter := oc(slotPG, bundle.Player{FTP: 90, Stamina: 50})
	cases := []struct {
		name      string
		makes     []bool
		made      int
		lastMiss  bool
		drawCount int
	}{
		{"none", nil, 0, false, 0},
		{"make", []bool{true}, 1, false, 3},
		{"miss", []bool{false}, 0, true, 3},
		{"miss then make", []bool{false, true}, 1, false, 6},
		{"make then miss", []bool{true, false}, 1, true, 6},
		{"make make miss", []bool{true, true, false}, 2, true, 9},
	}
	for _, c := range cases {
		r, err := rng.NewReplay(ftRaw(c.makes...))
		if err != nil {
			t.Fatal(err)
		}
		made, lastMiss := shootFreeThrowsLast(shooter, len(c.makes), r)
		if made != c.made || lastMiss != c.lastMiss {
			t.Errorf("%s: got (%d, %v), want (%d, %v)", c.name, made, lastMiss, c.made, c.lastMiss)
		}
		if n := len(r.Draws()); n != c.drawCount {
			t.Errorf("%s: %d draws, want %d", c.name, n, c.drawCount)
		}
	}
}

// TestFTReboundDrawOrder checks that a missed last free throw runs the full
// rebound in JSB's order (the team pick, then the two rebounder-pick draws,
// then the rebound-follow roll), that a made one draws nothing, and that the
// flag clears so a second call for the same foul draws nothing.
func TestFTReboundDrawOrder(t *testing.T) {
	b := richBundle()
	offense := newTeamState(b.Players, 7, false)
	defense := newTeamState(b.Players, 3, true)

	// A made last free throw: no rebound, no draw.
	r, err := rng.NewReplay(append(ftRaw(false, true), 1, 2, 3))
	if err != nil {
		t.Fatal(err)
	}
	gs := &gameState{rng: r, period: 1, clock: 600}
	gs.freeThrows(offense, defense, offense.players[0], defense.players[0], 2, 0, 0)
	if cont, _, end := gs.ftRebound(offense, defense, 0); cont || end != possNormal {
		t.Fatalf("made last FT: ftRebound = (%v, %v), want (false, possNormal)", cont, end)
	}
	if n := len(r.Draws()); n != 6 {
		t.Fatalf("made last FT: %d draws, want the 6 free-throw draws only", n)
	}

	// A missed last free throw: the team pick roll is raw 32767, so the
	// defense wins the board.
	stream := append(ftRaw(true, false), rng.RawMax, 16384, 16384, 16384, 16384, 16384, 16384, 16384)
	r, err = rng.NewReplay(stream)
	if err != nil {
		t.Fatal(err)
	}
	gs = &gameState{rng: r, period: 1, clock: 600}
	gs.freeThrows(offense, defense, offense.players[0], defense.players[0], 2, 0, 0)
	cont, _, _ := gs.ftRebound(offense, defense, 0)
	if cont {
		t.Fatal("missed last FT with a defensive board: offense kept the ball")
	}
	d := r.Draws()[6:]
	want := []string{"sim.reboundTeamRollDraw", "sim.rebounderSlot", "sim.randInt", "sim.reboundFollowRoll"}
	if len(d) < len(want) {
		t.Fatalf("missed last FT: %d rebound draws, want at least %d", len(d), len(want))
	}
	for i, w := range want {
		if d[i].Caller != w {
			t.Errorf("rebound draw %d from %s, want %s", i, d[i].Caller, w)
		}
	}
	n := len(r.Draws())
	if cont, _, end := gs.ftRebound(offense, defense, 0); cont || end != possNormal || len(r.Draws()) != n {
		t.Errorf("second ftRebound for the same foul drew or moved the trip")
	}
}

// TestFreeThrowsUseEnergyAfterSweep checks that free throws use the shooter's
// energy as the foul's substitution sweep left it, not the copy taken before
// the sweep. It repeats the recorded miss: a value of 876 and a roll of 873,
// which goes in at 310 energy and misses at -74, with the shooter already on
// the bench.
func TestFreeThrowsUseEnergyAfterSweep(t *testing.T) {
	b := richBundle()
	for _, c := range []struct {
		live float64
		made int
	}{{310, 1}, {-74, 0}} {
		offense := newTeamState(b.Players, 7, false)
		defense := newTeamState(b.Players, 3, true)
		shooter := offense.players[0]
		shooter.Composites, shooter.D68, shooter.energy = true, 876, 310
		offense.energy[shooter.PID] = c.live
		offense.players = offense.players[1:]
		r, err := rng.NewReplay([]int{28606, 100, 200})
		if err != nil {
			t.Fatal(err)
		}
		gs := &gameState{rng: r, period: 1, clock: 116}
		gs.freeThrows(offense, defense, shooter, defense.players[0], 1, 0, 0)
		if got := gs.events[len(gs.events)-1].FTMade; got != c.made {
			t.Errorf("energy %v: made %d, want %d", c.live, got, c.made)
		}
	}
}
