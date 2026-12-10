package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// TestRetentionThresholdReadsRebounderRates pins the keep bar to the
// rebounder's own rates. 64 real-life minutes make both per-48 rates exact:
// 48 two-point attempts give d88 = 36 and 16 offensive boards give db8 = 12,
// so the bar is 36/48 × 0.5 + 0.25 = 0.625 exactly. The team rebound
// strengths play no part, so the bar is the same whatever the lineups hold.
func TestRetentionThresholdReadsRebounderRates(t *testing.T) {
	reb := onCourt{Player: bundle.Player{RealLifeMIN: 64, RealLifeFGA: 60, RealLife3GA: 12, RealLifeORB: 16}}
	if got := retentionThreshold(reb); got != 0.625 {
		t.Fatalf("retentionThreshold = %v, want 0.625", got)
	}
	// A pure rebounder with no two-point attempts sits on the 0.25 floor; a
	// shooter with no offensive boards sits on the 0.75 ceiling.
	floor := onCourt{Player: bundle.Player{RealLifeMIN: 64, RealLifeORB: 16}}
	if got := retentionThreshold(floor); got != 0.25 {
		t.Fatalf("retentionThreshold(no 2PA) = %v, want 0.25", got)
	}
	ceiling := onCourt{Player: bundle.Player{RealLifeMIN: 64, RealLifeFGA: 48}}
	if got := retentionThreshold(ceiling); got != 0.75 {
		t.Fatalf("retentionThreshold(no ORB) = %v, want 0.75", got)
	}
	// Both rates 0 with real-life minutes: the ratio is 0/0.
	empty := onCourt{Player: bundle.Player{RealLifeMIN: 64}}
	if got := retentionThreshold(empty); !math.IsNaN(got) {
		t.Fatalf("retentionThreshold(no 2PA, no ORB) = %v, want NaN", got)
	}
}

// TestReboundTailKeepsBelowRetentionThreshold drives an offensive board whose
// follow roll passes the cut. A retention roll below the bar keeps the ball
// and takes the randInt(3) clock step after the three text draws. A roll equal
// to the bar loses it and takes no clock step. A NaN bar keeps the ball on any
// roll, the way JSB's unordered x87 compare does.
func TestReboundTailKeepsBelowRetentionThreshold(t *testing.T) {
	const follow = 30000 // well above the follow cut
	cases := []struct {
		name     string
		bar      float64
		raws     []int
		retained bool
		step     int
	}{
		// 20480/32768 = 0.625 exactly.
		{"below the bar", 0.625, []int{follow, 20479, 1, 2, 3, 16384}, true, 2},
		{"on the bar", 0.625, []int{follow, 20480, 1, 2, 3}, false, 0},
		{"NaN bar", math.NaN(), []int{follow, 32767, 1, 2, 3, 0}, true, 1},
	}
	for _, tc := range cases {
		r, err := rng.NewReplay(tc.raws)
		if err != nil {
			t.Fatalf("%s: replay: %v", tc.name, err)
		}
		tail := reboundTail(r, true, tc.bar)
		if tail.retained != tc.retained || tail.clockStep != tc.step || tail.armed {
			t.Fatalf("%s: tail = %+v, want retained %v, clock step %d, not armed", tc.name, tail, tc.retained, tc.step)
		}
		d := r.Draws()
		if len(d) != len(tc.raws) {
			t.Fatalf("%s: took %d draws, want %d", tc.name, len(d), len(tc.raws))
		}
		wantCallers := []string{"sim.reboundFollowRoll", "sim.reboundRetentionRoll",
			"sim.offensiveReboundTextDraws", "sim.offensiveReboundTextDraws", "sim.offensiveReboundTextDraws", "sim.randInt"}
		for k := range d {
			if d[k].API != "raw" || d[k].Value != tc.raws[k] || d[k].Caller != wantCallers[k] {
				t.Fatalf("%s: draw %d = %+v, want raw %d from %s", tc.name, k, d[k], tc.raws[k], wantCallers[k])
			}
		}
	}
}

// TestReboundTailNewTripOnlyOnFailedRetention pins which boards hand the same
// offense a new possession. A failed retention roll does, with no clock step,
// and so does a failed follow roll on an offensive board. A kept board
// continues the trip instead. Every defensive board ends the trip with no new
// trip.
func TestReboundTailNewTripOnlyOnFailedRetention(t *testing.T) {
	const follow = 30000 // well above the follow cut
	cases := []struct {
		name       string
		offenseWon bool
		raws       []int
		want       boardTail
	}{
		{"retention fails", true, []int{follow, 20480, 1, 2, 3}, boardTail{newTrip: true}},
		{"retention holds", true, []int{follow, 20479, 1, 2, 3, 16384}, boardTail{retained: true, clockStep: 2}},
		{"offensive follow fails", true, []int{0}, boardTail{newTrip: true, teamBoard: true}},
		{"defensive follow passes", false, []int{follow, 1, 2, 3}, boardTail{armed: true}},
		{"defensive follow fails", false, []int{0}, boardTail{teamBoard: true}},
	}
	for _, tc := range cases {
		r, err := rng.NewReplay(tc.raws)
		if err != nil {
			t.Fatalf("%s: replay: %v", tc.name, err)
		}
		if got := reboundTail(r, tc.offenseWon, 0.625); got != tc.want {
			t.Fatalf("%s: tail = %+v, want %+v", tc.name, got, tc.want)
		}
		if n := len(r.Draws()); n != len(tc.raws) {
			t.Fatalf("%s: took %d draws, want %d", tc.name, n, len(tc.raws))
		}
	}
}
