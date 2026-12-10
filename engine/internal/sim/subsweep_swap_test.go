package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// TestSweepPositionSwap pins each compared pair, the order they run in, and
// the unordered assists-per-turnover compare.
func TestSweepPositionSwap(t *testing.T) {
	type pl struct{ ast, tov, blk, drb float64 }
	even := pl{1, 1, 1, 1}
	cases := []struct {
		name string
		in   [5]pl
		want [5]int
	}{
		{"all ties stay", [5]pl{even, even, even, even, even}, [5]int{1, 2, 3, 4, 5}},
		{"higher ratio takes slot 1", [5]pl{{4, 4, 1, 1}, {3, 1, 1, 1}, even, even, even}, [5]int{2, 1, 3, 4, 5}},
		{"higher ratio stays in slot 1", [5]pl{{3, 1, 1, 1}, {4, 4, 1, 1}, even, even, even}, [5]int{1, 2, 3, 4, 5}},
		{"0/0 ratio swaps", [5]pl{{0, 0, 1, 1}, even, even, even, even}, [5]int{2, 1, 3, 4, 5}},
		{"higher block rate takes slot 4", [5]pl{even, even, {1, 1, 2, 1}, even, even}, [5]int{1, 2, 4, 3, 5}},
		{"higher rebound rate takes slot 5", [5]pl{even, even, even, {1, 1, 1, 2}, even}, [5]int{1, 2, 3, 5, 4}},
		{"slot 3 can reach slot 5", [5]pl{even, even, {1, 1, 2, 2}, even, even}, [5]int{1, 2, 4, 5, 3}},
		{"slots 2 and 3 are not compared", [5]pl{even, {1, 1, 9, 9}, even, even, even}, [5]int{1, 2, 3, 4, 5}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			var ps [5]bundle.Player
			for i, p := range c.in {
				ps[i] = bundle.Player{PID: i + 1, DefAST48: p.ast, DD8: p.tov, DE8: p.blk, DC0: p.drb}
			}
			sweepPositionSwap(&ps)
			for i := range ps {
				if ps[i].PID != c.want[i] {
					t.Fatalf("slot %d holds player %d, want %d", i+1, ps[i].PID, c.want[i])
				}
			}
		})
	}
}

// TestSwapPicks checks that an empty slot leaves the team's picks alone.
func TestSwapPicks(t *testing.T) {
	ts := &teamState{playerByPID: map[int]bundle.Player{}}
	for pid := 1; pid <= 5; pid++ {
		ts.playerByPID[pid] = bundle.Player{PID: pid, DefAST48: float64(pid), DD8: 1}
	}
	if got := ts.swapPicks([5]int{1, 2, 3, 4, 5}); got != [5]int{2, 1, 3, 4, 5} {
		t.Fatalf("full lineup: got %v", got)
	}
	if got := ts.swapPicks([5]int{1, 2, 0, 4, 5}); got != [5]int{1, 2, 0, 4, 5} {
		t.Fatalf("empty slot: got %v", got)
	}
}
