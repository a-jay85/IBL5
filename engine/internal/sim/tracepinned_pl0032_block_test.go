package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0032BlockPad is the value the replay feeds each block-step draw. The
// capture logs only the make roll's draws, so the two block draws are padded.
// At 16384 the slot draw is randInt(5) = 3 and the uniform roll is 0.5, above
// every blockProbability, so no block fires.
const pl0032BlockPad = 16384

// TestTracePinnedPl0032MissBlockDraws pins the draws that follow the live make
// roll on a miss. It runs every capture record through fieldGoalMade with one
// gameState per game, as TestTracePinnedPl0032LiveDraw does, and then runs
// creditBlock on each miss. Per record it asserts the make roll's draws equal
// the capture's in count, value and label, the row after and the make flag
// equal the capture's, and a miss then takes exactly two more raw draws: the
// block step's default slot from sim.randInt (FUN_0047f5a0), then the uniform
// roll from sim.blockRollDraw (FUN_005c6100). A make takes no block draw.
func TestTracePinnedPl0032MissBlockDraws(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0032.jsonl")
	games := map[int]*gameState{}
	offense, defense := &teamState{teamID: 1}, &teamState{teamID: 2}
	misses := 0
	for i, raw := range c.Records {
		rec, err := decodePl0032Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		values := append(append([]int(nil), rec.rand...), pl0032BlockPad, pl0032BlockPad)
		r, err := rng.NewReplay(values)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		gs := games[rec.game]
		if gs == nil {
			gs = &gameState{}
			games[rec.game] = gs
		}
		gs.rng = r
		var shooter, defender onCourt
		shooter.PID = rec.slot
		shooter.Consistency = rec.consistency
		shooter.Stamina = rec.dfc
		defender.PID = -1
		made := gs.fieldGoalMade(shooter, float64(rec.shotValue), rec.span)
		if made != rec.made {
			t.Fatalf("record %d: made %v, capture %v", i, made, rec.made)
		}
		if *gs.shotVariety[rec.slot] != rec.after {
			t.Fatalf("record %d: row after = %v, capture %v", i, *gs.shotVariety[rec.slot], rec.after)
		}
		events := len(gs.events)
		if !made {
			misses++
			gs.creditBlock(offense, defense, shooter, defender)
		}

		d := r.Draws()
		n := len(rec.rand)
		want := n
		if !made {
			want = n + 2
		}
		if len(d) != want {
			t.Fatalf("record %d: took %d draws, want %d (made %v)", i, len(d), want, made)
		}
		for j := 0; j < n; j++ {
			if d[j].API != "raw" || d[j].Value != rec.rand[j] || d[j].Caller != "sim.randInt" {
				t.Fatalf("record %d: make draw %d = %+v, want raw %d from sim.randInt", i, j, d[j], rec.rand[j])
			}
		}
		if made {
			continue
		}
		for k, w := range []struct{ caller, label string }{
			{"sim.randInt", "FUN_0047f5a0"},
			{"sim.blockRollDraw", "FUN_005c6100"},
		} {
			got := d[n+k]
			if got.API != "raw" || got.Value != pl0032BlockPad || got.Caller != w.caller {
				t.Fatalf("record %d: block draw %d = %+v, want raw %d from %s", i, k, got, pl0032BlockPad, w.caller)
			}
			if label := DrawSites[got.Caller]; label != w.label {
				t.Fatalf("record %d: DrawSites[%q] = %q, want %s", i, got.Caller, label, w.label)
			}
		}
		if len(gs.events) != events {
			t.Fatalf("record %d: a 0.5 block roll emitted %d events, want none", i, len(gs.events)-events)
		}
	}
	if misses == 0 || misses == len(c.Records) {
		t.Fatalf("capture holds %d misses over %d records, want both makes and misses", misses, len(c.Records))
	}
}

// TestBlockRollDrawScalesRaw pins the block roll's cut on raw × 1/32768: a
// full-rated, fully fresh blocker against a cold shooter blocks at
// blockFraction × (1 − blockDirectionMod) = 0.0576. Raw 1887 scales to
// 0.05759 and blocks. Raw 1888 scales to 0.05762 and does not.
func TestBlockRollDrawScalesRaw(t *testing.T) {
	defender := onCourt{fatigue: 1}
	defender.PID = 7
	defender.BLK = int(blockRatingScale)
	for _, tc := range []struct {
		raw     int
		blocked bool
	}{
		{raw: 1887, blocked: true},
		{raw: 1888, blocked: false},
	} {
		r, err := rng.NewReplay([]int{0, tc.raw})
		if err != nil {
			t.Fatal(err)
		}
		gs := &gameState{rng: r}
		if got := gs.blockRoll(onCourt{}, defender); got != tc.blocked {
			t.Errorf("raw %d: blocked %v, want %v", tc.raw, got, tc.blocked)
		}
	}
}

// TestThreePtMissBlockDraws pins the block step on a 3pt miss: right after the
// make roll's draws come a raw draw from sim.randInt and a raw draw from
// sim.blockRollDraw, then the raw shooting-foul roll from sim.threePtFoulRoll.
func TestThreePtMissBlockDraws(t *testing.T) {
	values := make([]int, 64)
	for i := range values {
		values[i] = pl0032BlockPad
	}
	r, err := rng.NewReplay(values)
	if err != nil {
		t.Fatal(err)
	}
	offense, defense := twoTeams()
	gs := &gameState{rng: r, period: 1, clock: 600}
	if res := gs.threePtShot(offense, defense, offense.players[0], defense.players[0], 0, result.OriginInitial, 0); res != threePtMissed {
		t.Fatalf("threePtShot = %v, want threePtMissed", res)
	}
	d := r.Draws()
	if len(d) < 3 {
		t.Fatalf("took %d draws, want at least 3", len(d))
	}
	tail := d[len(d)-3:]
	for k, want := range []string{"sim.randInt", "sim.blockRollDraw", "sim.threePtFoulRoll"} {
		if tail[k].Caller != want {
			t.Fatalf("draw %d from the end = %+v, want caller %s", 3-k, tail[k], want)
		}
	}
	if tail[0].API != "raw" || tail[1].API != "raw" || tail[2].API != "raw" {
		t.Fatalf("block and foul draws %+v, want three raw draws", tail)
	}
}
