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
			refillAcrossFoulLimit([2]*teamState{v, h}, &picks, false)
			if picks != tc.want {
				t.Fatalf("picks = %v, want %v", picks, tc.want)
			}
		})
	}
}

// JSB copies the home lineup into the visitors' table of guards before it
// refills the home team, so the visitors face the replaced players' defense.
func TestRefillLeavesStaleHomeGuards(t *testing.T) {
	team := func(first int) *teamState {
		ts := &teamState{fouls: map[int]int{}, playerByPID: map[int]bundle.Player{}}
		for pid := first; pid < first+8; pid++ {
			p := bundle.Player{PID: pid, Name: "P"}
			ts.roster = append(ts.roster, p)
			ts.playerByPID[pid] = p
		}
		return ts
	}
	guards := func(ts *teamState, picks [5]int) (got [5]int) {
		for i, pid := range picks {
			got[i] = ts.guardAtSlot(onCourt{Player: ts.playerByPID[pid], slot: i + 1}).PID
		}
		return got
	}
	visitor, home := [5]int{18, 17, 16, 15, 14}, [5]int{28, 27, 26, 25, 24}
	v, h := team(11), team(21)
	teams := [2]*teamState{v, h}

	v.fouls[15] = 7
	picks := [2][5]int{visitor, home}
	refillAcrossFoulLimit(teams, &picks, false)
	if got := guards(h, picks[1]); got != home {
		t.Errorf("home guards after a home refill = %v, want the replaced %v", got, home)
	}
	if got := guards(v, picks[0]); got != visitor {
		t.Errorf("visitor guards = %v, want %v", got, visitor)
	}

	// The next sweep without a refill clears the old guards.
	v.fouls[15] = 5
	picks = [2][5]int{visitor, home}
	refillAcrossFoulLimit(teams, &picks, false)
	if h.staleGuards != [5]int{} {
		t.Errorf("stale guards %v left after a sweep with no refill", h.staleGuards)
	}

	// A visitor refill leaves no old guards: JSB copies that lineup afterwards.
	h.fouls[24] = 7
	picks = [2][5]int{visitor, home}
	refillAcrossFoulLimit(teams, &picks, false)
	if got := guards(v, picks[0]); got != picks[0] {
		t.Errorf("visitor guards after a visitor refill = %v, want the floor %v", got, picks[0])
	}
}
