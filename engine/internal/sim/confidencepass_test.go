package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// TestAdjustConfidenceSkipsTheSecondRoll covers the one path the pl-0044
// capture never takes: a player at or over the minutes cut who does not beat
// the expected minutes. The row takes one draw and the minutes check leaves
// confidence alone.
func TestAdjustConfidenceSkipsTheSecondRoll(t *testing.T) {
	g := confidenceGame{FirstScore: 100, SecondScore: 90, SeasonGames: 10}
	for _, tc := range []struct {
		name  string
		p     confidencePlayer
		draws int
	}{
		{"equal to expected", confidencePlayer{Confidence: 5, Games: 10, Minutes: 400, BaseGames: 10, BaseMinutes: 400}, 1},
		{"under expected, over the cut", confidencePlayer{Confidence: 5, Games: 10, Minutes: 360, BaseGames: 10, BaseMinutes: 400}, 1},
		{"under expected, under the cut", confidencePlayer{Confidence: 5, Games: 10, Minutes: 350, BaseGames: 10, BaseMinutes: 400}, 2},
	} {
		r, err := rng.NewReplay([]int{32767, 32767})
		if err != nil {
			t.Fatal(err)
		}
		got := adjustConfidence(tc.p, 1, g, r)
		if n := len(r.Draws()); n != tc.draws || got.After != 5 {
			t.Errorf("%s: %d draws, confidence %d, want %d draws, confidence 5", tc.name, n, got.After, tc.draws)
		}
		if none := got.Branch == confidenceBranchNone; none != (tc.draws == 1) {
			t.Errorf("%s: branch %q with %d draws", tc.name, got.Branch, tc.draws)
		}
	}
}

// TestConfidenceResultOnATie checks that a tied game moves no one.
func TestConfidenceResultOnATie(t *testing.T) {
	for _, slot := range []int{1, 30, 31, 60, 61, 64} {
		if got := confidenceResult(slot, confidenceGame{FirstScore: 90, SecondScore: 90}); got != 0 {
			t.Errorf("slot %d: %d, want 0", slot, got)
		}
	}
}
