package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

func TestBenchScan(t *testing.T) {
	roster := func() *teamState {
		ts := &teamState{fouls: map[int]int{}, injured: map[int]bool{}}
		for pid := 1; pid <= 8; pid++ {
			ts.roster = append(ts.roster, bundle.Player{PID: pid, Name: "P"})
		}
		return ts
	}
	ladder := func(pids ...int) *[ladderEntries]ladderEntry {
		var rec [ladderEntries]ladderEntry
		for i, pid := range pids {
			rec[i].Cand = pid
		}
		return &rec
	}
	tests := []struct {
		name  string
		picks [5]int
		rec   *[ladderEntries]ladderEntry
		setup func(*teamState)
		want  int
	}{
		{"last ladder player in roster order, not ladder order", [5]int{1, 2, 3, 4, 0}, ladder(7, 5, 4), nil, 7},
		{"picked players are passed over", [5]int{1, 2, 3, 7, 0}, ladder(7, 5), nil, 5},
		{"a fouled-out player is passed over", [5]int{1, 2, 3, 4, 0}, ladder(7, 5), func(ts *teamState) { ts.fouls[7] = 6 }, 5},
		{"a player hurt four games is passed over", [5]int{1, 2, 3, 4, 0}, ladder(7, 5), func(ts *teamState) { ts.markInjured(7, 4) }, 5},
		{"a player hurt three games still fits", [5]int{1, 2, 3, 4, 0}, ladder(7, 5), func(ts *teamState) { ts.markInjured(7, 3) }, 7},
		{"ladder used up: last free player on the roster", [5]int{1, 2, 3, 4, 0}, ladder(1, 2), nil, 8},
		{"nobody left", [5]int{1, 2, 3, 4, 0}, ladder(1), func(ts *teamState) {
			for pid := 5; pid <= 8; pid++ {
				ts.fouls[pid] = 6
			}
		}, 0},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			ts := roster()
			if tc.setup != nil {
				tc.setup(ts)
			}
			if got := ts.benchScan(tc.picks, tc.rec); got != tc.want {
				t.Fatalf("benchScan = %d, want %d", got, tc.want)
			}
		})
	}
}
