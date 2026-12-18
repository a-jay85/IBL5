package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

func TestRefillAcrossFoulLimit(t *testing.T) {
	team := func(first int) *teamState {
		ts := &teamState{fouls: map[int]int{}, injured: map[int]bool{}}
		for pid := first; pid < first+8; pid++ {
			ts.roster = append(ts.roster, bundle.Player{PID: pid, Name: "P"})
		}
		return ts
	}
	visitor, home := [5]int{18, 17, 16, 15, 14}, [5]int{28, 27, 26, 25, 24}
	tests := []struct {
		name  string
		setup func(v, h *teamState)
		want  [2][5]int
	}{
		{"nobody past six fouls", func(v, _ *teamState) { v.fouls[18] = 6 }, [2][5]int{visitor, home}},
		{"a benched player past six fouls does not count", func(v, _ *teamState) { v.fouls[11] = 7 }, [2][5]int{visitor, home}},
		{"visitor's seventh foul refills the home lineup", func(v, _ *teamState) { v.fouls[15] = 7 },
			[2][5]int{visitor, {21, 22, 23, 24, 25}}},
		{"the refill passes over a player at six fouls but not a hurt one", func(v, h *teamState) {
			v.fouls[15] = 7
			h.fouls[22] = 6
			h.markInjured(23, 9)
		}, [2][5]int{visitor, {21, 23, 24, 25, 26}}},
		{"home's seventh foul refills the visitor lineup", func(_, h *teamState) { h.fouls[24] = 7 },
			[2][5]int{{11, 12, 13, 14, 15}, home}},
		{"the visitor refill removes the seven-foul visitor before the home test", func(v, h *teamState) {
			v.fouls[15] = 7
			h.fouls[24] = 7
		}, [2][5]int{{11, 12, 13, 14, 16}, home}},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			v, h := team(11), team(21)
			tc.setup(v, h)
			picks := [2][5]int{visitor, home}
			refillAcrossFoulLimit([2]*teamState{v, h}, &picks)
			if picks != tc.want {
				t.Fatalf("picks = %v, want %v", picks, tc.want)
			}
		})
	}
}
