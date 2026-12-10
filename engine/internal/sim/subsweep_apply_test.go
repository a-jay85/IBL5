package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// TestApplySweepPicks_NoDuplicate: a slot the sweep could not fill keeps its
// player, or takes one nobody picked when its own player moved.
func TestApplySweepPicks_NoDuplicate(t *testing.T) {
	for _, tc := range []struct {
		name        string
		picks, want [5]int
	}{
		{"player 1 moved to slot 5", [5]int{0, 2, 3, 4, 1}, [5]int{5, 2, 3, 4, 1}},
		{"no picks", [5]int{0, 0, 0, 0, 0}, [5]int{1, 2, 3, 4, 5}},
		{"one moved, one kept", [5]int{2, 0, 3, 4, 0}, [5]int{2, 1, 3, 4, 5}},
	} {
		ts := &teamState{playerByPID: map[int]bundle.Player{}}
		for s := 1; s <= 5; s++ {
			p := bundle.Player{PID: s, TeamID: 1}
			ts.playerByPID[s] = p
			ts.players = append(ts.players, onCourt{Player: p, slot: s})
		}
		ts.applySweepPicks(tc.picks, 4, 60, func(result.Event) {})
		var got [5]int
		for _, p := range ts.players {
			got[p.slot-1] = p.PID
		}
		if got != tc.want {
			t.Errorf("%s: %v on the floor, want %v", tc.name, got, tc.want)
		}
	}
}
