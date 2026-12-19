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

// benchTeam is a team of n named players with PIDs first to first+n-1.
func benchTeam(first, n int) *teamState {
	ts := &teamState{fouls: map[int]int{}, injured: map[int]bool{}}
	for pid := first; pid < first+n; pid++ {
		ts.roster = append(ts.roster, bundle.Player{PID: pid, Name: "P"})
	}
	return ts
}

// The expected lineups are worked by hand from decompile 95583-95632.
func TestBenchScanThirdPassFillsAllFive(t *testing.T) {
	foulOut := func(pids ...int) func(*teamState) {
		return func(ts *teamState) {
			for _, pid := range pids {
				ts.fouls[pid] = 6
			}
		}
	}
	tests := []struct {
		name      string
		roster    int
		picks     [5]int
		lastEmpty bool
		setup     func(*teamState)
		want      [5]int
		short     bool
	}{
		{"four healthy: the limits drop and the seated four sit", 9, [5]int{1, 2, 3, 4, 0}, true,
			foulOut(5, 6, 7, 8, 9), [5]int{9, 8, 7, 6, 5}, true},
		{"an injured bench plays too", 9, [5]int{1, 2, 3, 4, 0}, true, func(ts *teamState) {
			for pid := 5; pid <= 9; pid++ {
				ts.markInjured(pid, 9)
			}
		}, [5]int{9, 8, 7, 6, 5}, true},
		{"a bench of two repeats its last man", 6, [5]int{1, 2, 3, 4, 0}, true,
			foulOut(5, 6), [5]int{6, 5, 5, 5, 5}, true},
		{"slot 5 was filled, so the healthy count is 0 and the limits drop", 9, [5]int{1, 2, 3, 0, 5}, false,
			foulOut(6, 7, 8, 9), [5]int{9, 8, 7, 6, 4}, true},
		{"five healthy: the limits stay", 12, [5]int{1, 2, 3, 0, 0}, true,
			foulOut(6, 12), [5]int{11, 10, 9, 8, 7}, false},
		{"nobody free leaves every slot empty", 4, [5]int{1, 2, 3, 4, 0}, true,
			nil, [5]int{}, true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			ts := benchTeam(1, tc.roster)
			if tc.setup != nil {
				tc.setup(ts)
			}
			got, short := ts.benchRefill(tc.picks, tc.lastEmpty)
			if got != tc.want || short != tc.short {
				t.Fatalf("benchRefill = %v short %v, want %v short %v", got, short, tc.want, tc.short)
			}
		})
	}
}

// An empty slot in one lineup refills the other team from the top of its
// roster. The visitor goes first, so the home test reads the new visitor five.
func TestRefillAcrossFoulLimitEmptySlot(t *testing.T) {
	visitor, home := [5]int{18, 17, 16, 15, 14}, [5]int{28, 27, 26, 25, 24}
	refilledV, refilledH := [5]int{11, 12, 13, 14, 15}, [5]int{21, 22, 23, 24, 25}
	holed := func(picks [5]int) [5]int { picks[2] = 0; return picks }
	tests := []struct {
		name       string
		picks      [2][5]int
		refillBoth bool
		setup      func(v, h *teamState)
		want       [2][5]int
	}{
		{"full lineups stay", [2][5]int{visitor, home}, false, nil, [2][5]int{visitor, home}},
		{"a hole in the visitor lineup refills the home team", [2][5]int{holed(visitor), home}, false, nil,
			[2][5]int{holed(visitor), refilledH}},
		{"a hole in the home lineup refills the visitors", [2][5]int{visitor, holed(home)}, false, nil,
			[2][5]int{refilledV, holed(home)}},
		{"the visitor refill fills the hole the home test would read", [2][5]int{holed(visitor), holed(home)}, false, nil,
			[2][5]int{refilledV, holed(home)}},
		{"a short bench refills both teams", [2][5]int{visitor, home}, true, nil, [2][5]int{refilledV, refilledH}},
		{"the refill passes over a fouled-out player", [2][5]int{visitor, home}, true,
			func(v, _ *teamState) { v.fouls[12] = 6 }, [2][5]int{{11, 13, 14, 15, 16}, refilledH}},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			v, h := benchTeam(11, 8), benchTeam(21, 8)
			if tc.setup != nil {
				tc.setup(v, h)
			}
			picks := tc.picks
			refillAcrossFoulLimit([2]*teamState{v, h}, &picks, tc.refillBoth)
			if picks != tc.want {
				t.Fatalf("picks = %v, want %v", picks, tc.want)
			}
		})
	}
}
