package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// --- matrix #6: a block credits the picked blocker ---------------------------

// creditBlock no longer writes box rows: a block is signalled solely by the
// emitted EventBlock (TeamID = offense, PlayerID = shooter, DefenderID = blocker),
// from which aggregateBoxes credits the defender's GameBLK. Only slot 1 carries
// block weight here, so any nonzero roll that blocks picks slot 1.
func TestCreditBlock_CreditsDefenderOnMiss(t *testing.T) {
	for seed := uint64(1); seed < 500; seed++ {
		offense, defense := twoTeams()
		shooter := offense.players[0]
		defender := defense.players[0]
		defense.players[0].DE8 = 5 // the only defender with block weight
		gs := &gameState{rng: rng.New(seed), period: 1, clock: 500, leagueBlk48: 2}

		score0 := offense.score
		before := len(gs.events)
		gs.creditBlock(offense, defense, shooter, defender)

		var blocks []result.Event
		for _, e := range gs.events[before:] {
			if e.Kind == result.EventBlock {
				blocks = append(blocks, e)
			}
		}
		if len(blocks) == 0 {
			continue // this seed did not roll a block; try the next
		}

		// A block neither scores points nor invents a make.
		if offense.score != score0 {
			t.Errorf("score changed on a block: %d → %d", score0, offense.score)
		}
		if len(blocks) != 1 {
			t.Fatalf("expected 1 EventBlock, got %d", len(blocks))
		}
		ev := blocks[0]
		if ev.TeamID != offense.teamID || ev.PlayerID != shooter.PID || ev.DefenderID != defender.PID {
			t.Errorf("EventBlock = %+v, want TeamID=%d PlayerID=%d DefenderID=%d",
				ev, offense.teamID, shooter.PID, defender.PID)
		}
		if defense.box(ev.DefenderID).GameBLK != 0 {
			t.Error("creditBlock must not write GameBLK (box is event-derived)")
		}
		return
	}
	t.Fatal("no seed in range produced a block")
}

// --- matrix #7: a block never flips a make → miss ----------------------------
//
// creditBlock only ever emits an EventBlock; it is gated by the caller to fire
// solely on a missed field goal. This verifies it cannot add a made shot or
// change the score even when forced to fire.
func TestCreditBlock_NeverFlipsMake(t *testing.T) {
	offense, defense := twoTeams()
	shooter := offense.players[0]
	defender := defense.players[0]
	defense.players[0].DE8 = 5
	// Pre-credit a made shot, as the half-court loop would on a make.
	gs := &gameState{rng: rng.New(1), period: 1, clock: 500, leagueBlk48: 2}
	gs.creditMadeFieldGoal(offense, shooter, result.ShotTwoPoint, result.OriginInitial, 0)
	score0 := offense.score

	// Force a block by looping seeds; assert no make event and an unchanged score.
	blocked := false
	for seed := uint64(1); seed < 500 && !blocked; seed++ {
		gs.rng = rng.New(seed)
		before := len(gs.events)
		gs.creditBlock(offense, defense, shooter, defender)
		for _, e := range gs.events[before:] {
			switch e.Kind {
			case result.EventBlock:
				blocked = true
			case result.EventShotMake:
				t.Errorf("seed %d: creditBlock emitted a make event", seed)
			}
		}
	}
	if !blocked {
		t.Fatal("no seed in range produced a block")
	}
	if offense.score != score0 {
		t.Errorf("score changed: %d → %d", score0, offense.score)
	}
}

// --- matrix #8: a free-throw miss is never block-eligible --------------------
//
// The free-throw path (gs.freeThrows) must never credit a block or emit an
// EventBlock — blocks fire only on 2pt/3pt misses.
func TestFreeThrows_NeverBlocked(t *testing.T) {
	for seed := uint64(1); seed <= 100; seed++ {
		offense, defense := twoTeams()
		shooter := offense.players[0]
		defender := defense.players[0]
		gs := &gameState{rng: rng.New(seed), period: 1, clock: 500}
		gs.freeThrows(offense, defense, shooter, defender, 2, 0, result.FoulSiteShootingTwo)
		for _, e := range gs.events {
			if e.Kind == result.EventBlock {
				t.Fatalf("seed %d: free-throw path emitted an EventBlock", seed)
			}
		}
	}
}

// --- matrix #9: blockPick's edge cases --------------------------------------

// TestBlockPick_Edges pins the pick's edges: a zero roll keeps the default
// slot even with no block weight, a roll above the capped block total is no
// block, and a missed three reads the three-point miss volume.
func TestBlockPick_Edges(t *testing.T) {
	var slots [5]blockSlotInput
	for k := range slots {
		slots[k] = blockSlotInput{d88: 10, d60: 500, da8: 4, d80: 250}
	}

	// Raw 16384 → default slot 3; raw 0 → a zero roll.
	r, err := rng.NewReplay([]int{16384, 0})
	if err != nil {
		t.Fatal(err)
	}
	if res := blockPick(slots, false, 2, r); res.slot != 3 || res.defaultSlot != 3 {
		t.Errorf("zero roll: slot %d (default %d), want the default slot 3", res.slot, res.defaultSlot)
	}

	// Two misses: each defender misses 10 − 500×10×0.001 = 5 twos, so the
	// total is 25. Slot 2 alone blocks with weight 1×1×0.96.
	slots[1].de8 = 1
	for _, tc := range []struct {
		raw, slot int
	}{
		{raw: 1, slot: 2},     // roll ≈ 0.0008, inside (0, 0.96]
		{raw: 1258, slot: 2},  // roll ≈ 0.9598
		{raw: 1259, slot: 0},  // roll ≈ 0.9605, above the block total
		{raw: 32767, slot: 0}, // roll ≈ 25
	} {
		r, err := rng.NewReplay([]int{0, tc.raw})
		if err != nil {
			t.Fatal(err)
		}
		res := blockPick(slots, false, 2, r)
		if res.slot != tc.slot {
			t.Errorf("two, raw %d: slot %d (roll %v, cum1 %v), want %d", tc.raw, res.slot, res.roll, res.cum1, tc.slot)
		}
		if res.cum2[4] != 25 {
			t.Errorf("two: miss volume %v, want 25", res.cum2[4])
		}
	}

	// A missed three: each defender misses 4 − 250×4×0.001 = 3, so the total is
	// 15, and slot 2's weight drops to 1×1×0.04.
	r, err = rng.NewReplay([]int{0, 0})
	if err != nil {
		t.Fatal(err)
	}
	res := blockPick(slots, true, 2, r)
	if res.cum2[4] != 15 {
		t.Errorf("three: miss volume %v, want 15", res.cum2[4])
	}
	if w := res.weights[1]; w < 0.0399 || w > 0.0401 {
		t.Errorf("three: slot 2 weight %v, want about 0.04", w)
	}
}

// TestBlockRoll_ShortLineupFallsBack pins blockRoll's fallback: a pick on a
// slot the lineup does not fill credits the contesting defender.
func TestBlockRoll_ShortLineupFallsBack(t *testing.T) {
	r, err := rng.NewReplay([]int{32767, 0}) // default slot 5, zero roll
	if err != nil {
		t.Fatal(err)
	}
	var defender onCourt
	defender.PID = 9
	gs := &gameState{rng: r, leagueBlk48: 1}
	got, ok := gs.blockRoll([]onCourt{{}}, defender, false)
	if !ok || got.PID != 9 {
		t.Errorf("blockRoll = (%d, %v), want the contesting defender 9 blocking", got.PID, ok)
	}
}
