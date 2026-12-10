package sim

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// forEachFixtureGame simulates the golden fixture bundle over seeds 1..seeds,
// the way countAndOnes builds each game, and hands fn every game's events.
func forEachFixtureGame(t *testing.T, seeds int, fn func(events []result.Event)) {
	t.Helper()
	in, err := os.ReadFile(filepath.Join("testdata", "bundle.json"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	b, err := bundle.Decode(in)
	if err != nil {
		t.Fatalf("decode fixture: %v", err)
	}
	for s := 1; s <= seeds; s++ {
		for _, g := range Simulate(b, b.Seed+uint64(s)).Games {
			fn(g.Events)
		}
	}
}

// lastNonFoul returns the nearest event before index i that is not an
// EventFoul, and false when there is none.
func lastNonFoul(events []result.Event, i int) (result.Event, bool) {
	for j := i - 1; j >= 0; j-- {
		if events[j].Kind != result.EventFoul {
			return events[j], true
		}
	}
	return result.Event{}, false
}

// TestThreePtFoulFires pins the strict < on _DAT_00669e80 (94054-94060 and
// 94147-94148).
func TestThreePtFoulFires(t *testing.T) {
	for _, c := range []struct {
		draw float64
		want bool
	}{{0, true}, {0.0099, true}, {0.01, false}, {0.5, false}} {
		if got := threePtFoulFires(c.draw); got != c.want {
			t.Errorf("threePtFoulFires(%v) = %v, want %v", c.draw, got, c.want)
		}
	}
}

// threePtTestState builds a bare gameState and two richBundle teams for
// direct threePtShot calls.
func threePtTestState(seed uint64) (*gameState, *teamState, *teamState) {
	b := richBundle()
	offense := newTeamState(b.Players, 7, false)
	defense := newTeamState(b.Players, 3, true)
	return &gameState{rng: rng.New(seed), period: 1, clock: 600}, offense, defense
}

// blockedThreeTestState is threePtTestState with block weight on every
// defender and a league BLK/48, so a missed three can be blocked.
func blockedThreeTestState(seed uint64) (*gameState, *teamState, *teamState) {
	gs, offense, defense := threePtTestState(seed)
	gs.leagueBlk48 = 10
	for k := range defense.players {
		defense.players[k].DE8 = 40
	}
	return gs, offense, defense
}

// fourPointTrials is how many guaranteed-make 3s TestThreePtFourPointPlay
// shoots. The golden fixture makes about 5 threes over 500 seeds, too few for
// a 1% roll, so the test drives threePtShot directly with a shot value above
// every rand_int(1000) roll.
const fourPointTrials = 5000

// TestThreePtFourPointPlay requires the made-3 roll (94054-94060) to produce
// 1-FT trips right after a made 3 by the same shooter, and keeps them at or
// under 3% of made 3s so the roll stays a 1% event.
func TestThreePtFourPointPlay(t *testing.T) {
	gs, offense, defense := threePtTestState(1)
	shooter, defender := offense.players[0], defense.players[0]
	for i := 0; i < fourPointTrials; i++ {
		if res := gs.threePtShot(offense, defense, shooter, defender, 2000, result.OriginInitial, 0); res != threePtMade {
			t.Fatalf("trial %d: threePtShot = %v with shot value 2000, want threePtMade", i, res)
		}
	}
	made3, fourPoint := 0, 0
	for i, e := range gs.events {
		switch e.Kind {
		case result.EventShotMake:
			if e.ShotType == result.ShotThree {
				made3++
			}
		case result.EventFreeThrow:
			if e.FTAttempts != 1 {
				t.Errorf("free-throw trip with %d attempts after a made 3, want 1", e.FTAttempts)
				continue
			}
			prev, ok := lastNonFoul(gs.events, i)
			if ok && prev.Kind == result.EventShotMake && prev.ShotType == result.ShotThree && prev.PlayerID == e.PlayerID {
				fourPoint++
			}
		}
	}
	t.Logf("four-point plays: %d of %d made 3s", fourPoint, made3)
	if made3 != fourPointTrials {
		t.Fatalf("made 3s = %d, want %d", made3, fourPointTrials)
	}
	if fourPoint == 0 {
		t.Fatal("no four-point play after a made 3; the made-3 roll never fired")
	}
	if fourPoint*100 > made3*3 {
		t.Errorf("four-point plays = %d of %d made 3s, above 3%%", fourPoint, made3)
	}
}

// TestThreePtMissFoulShootsThree checks the missed-3 roll (94102-94150) over
// the fixture seeds: fouled 3s shoot 3-FT trips, book no FGA, and never
// follow a block, since a fouled miss credits no block.
func TestThreePtMissFoulShootsThree(t *testing.T) {
	trips := 0
	forEachFixtureGame(t, andOneSplitSeeds, func(events []result.Event) {
		for i, e := range events {
			if e.Kind != result.EventFreeThrow || e.FTAttempts != 3 {
				continue
			}
			trips++
			prev, ok := lastNonFoul(events, i)
			if ok && prev.PlayerID == e.PlayerID && prev.ShotType == result.ShotThree &&
				(prev.Kind == result.EventShotAttempt || prev.Kind == result.EventShotMiss) {
				t.Errorf("3-FT trip by %d follows its own 3pt %v event: the fouled miss booked an FGA", e.PlayerID, prev.Kind)
			}
			if i > 1 && events[i-1].Kind == result.EventFoul && events[i-2].Kind == result.EventBlock {
				t.Errorf("3-FT trip by %d follows a block: a fouled miss credited a block", e.PlayerID)
			}
		}
	})
	t.Logf("3-FT trips over %d seeds: %d", andOneSplitSeeds, trips)
	if trips == 0 {
		t.Fatal("no 3-FT trip found; the fouled missed 3 never fired")
	}
}

// blockedThreeReplay shoots one missed three (shot value 0) on
// blockedThreeTestState, with a replay RNG fed 256 raw draws of PCG seed s and
// the block roll forced to zero, which always blocks against the rated
// defenders. A first pass finds the block roll's draw position; the second pass
// forces that draw. It returns the result, the events, the draw log, and
// whether the shot was blocked (a zero roll picks a blocker; a blocked three
// that rolls a foul credits no EventBlock, so the event cannot say).
func blockedThreeReplay(t *testing.T, s uint64) (threePtResult, []result.Event, []rng.Draw, bool) {
	t.Helper()
	src := rng.New(s)
	vals := make([]int, 256)
	for i := range vals {
		vals[i] = src.Raw()
	}
	shoot := func(v []int) (*gameState, *teamState, threePtResult, []rng.Draw) {
		r, err := rng.NewReplay(v)
		if err != nil {
			t.Fatalf("seed %d: replay: %v", s, err)
		}
		gs, offense, defense := blockedThreeTestState(s)
		gs.rng = r
		res := gs.threePtShot(offense, defense, offense.players[0], defense.players[0], 0, result.OriginInitial, 0)
		return gs, defense, res, r.Draws()
	}
	_, _, _, probe := shoot(vals)
	at := blockRollIndex(probe)
	if at < 0 {
		t.Fatalf("seed %d: no block roll draw in %v", s, probe)
	}
	vals[at] = 0
	gs, defense, res, draws := shoot(vals)
	zero, err := rng.NewReplay([]int{0, 0})
	if err != nil {
		t.Fatalf("seed %d: replay: %v", s, err)
	}
	blocked := blockPick(blockSlotInputs(defense.players), true, blockCapBase(gs.leagueBlk48), zero).slot != 0
	return res, gs.events, draws, blocked
}

// blockRollIndex returns the index of the block roll's draw, or -1.
func blockRollIndex(draws []rng.Draw) int {
	for i, d := range draws {
		if d.Caller == "sim.blockRollDraw" {
			return i
		}
	}
	return -1
}

// foulDrawAfterBlock reports whether the draw right after the block roll is a
// raw threePtFoulRoll draw. A blocked three takes no block-text draws between
// the two (pl-0009; FUN_004efcd0 draws nothing).
func foulDrawAfterBlock(draws []rng.Draw) bool {
	at := blockRollIndex(draws)
	if at < 0 || at+1 >= len(draws) {
		return false
	}
	return draws[at+1].Caller == "sim.threePtFoulRoll" && draws[at+1].API == "raw"
}

// TestThreePtBlockedMissRollsFoul pins the pl-0009 foul3_roll fact: JSB draws
// the missed-3 foul roll on a blocked miss too. A blocked miss whose roll does
// not fire spends the roll's one raw draw right after the block roll, with no
// block-text draws between them, stays a miss, and credits the block.
func TestThreePtBlockedMissRollsFoul(t *testing.T) {
	for s := uint64(1); s <= 20000; s++ {
		res, events, draws, blocked := blockedThreeReplay(t, s)
		if !blocked || res != threePtMissed {
			continue
		}
		if !foulDrawAfterBlock(draws) {
			t.Fatalf("blocked miss (seed %d) drew no foul roll after the block; draws %v", s, draws)
		}
		if len(events) == 0 || events[len(events)-1].Kind != result.EventBlock {
			t.Fatalf("blocked miss (seed %d) events = %+v, want attempt, miss, block", s, events)
		}
		return
	}
	t.Fatal("no seed gives a blocked miss")
}

// TestThreePtBlockedMissFoulVerdict pins what a firing roll does on a blocked
// miss: the miss becomes a fouled three, shoots a 3-FT trip, and credits no
// block. The pl-0009 capture holds no blocked record whose roll fires, so this
// keeps the unblocked path's outcome on both paths.
func TestThreePtBlockedMissFoulVerdict(t *testing.T) {
	for s := uint64(1); s <= 200000; s++ {
		res, events, draws, blocked := blockedThreeReplay(t, s)
		if !blocked || res != threePtFouled {
			continue
		}
		if !foulDrawAfterBlock(draws) {
			t.Fatalf("fouled blocked miss (seed %d) drew no foul roll after the block", s)
		}
		trips := 0
		for _, e := range events {
			switch {
			case e.Kind == result.EventBlock:
				t.Errorf("fouled blocked miss (seed %d) credited a block", s)
			case e.Kind == result.EventFreeThrow && e.FTAttempts == 3:
				trips++
			}
		}
		if trips != 1 {
			t.Errorf("fouled blocked miss (seed %d) shot %d 3-FT trips, want 1", s, trips)
		}
		return
	}
	t.Fatal("no seed gives a blocked miss whose foul roll fires")
}
