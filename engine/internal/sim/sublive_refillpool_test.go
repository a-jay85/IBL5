package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// The closing refill reads league records, so it can pick a player who did not
// dress, and the last record of the team before.
func TestRefillReadsLeagueRecords(t *testing.T) {
	// Team 2 owns records 31 to 60. The refill reads 30 to 44.
	player := func(pid, team, record int) bundle.Player {
		return bundle.Player{
			PID: pid, Name: "P", TeamID: team, Ordinal: record, DCCanPlayInGame: 1,
			Stamina: 30, RealLifeMIN: 2000, DF0: 4, STL: 50, Foul: 50,
		}
	}
	base := func() []bundle.Player {
		// Out of record order on purpose.
		ps := []bundle.Player{player(9, 2, 45), player(8, 2, 44)}
		for i := 1; i <= 6; i++ {
			ps = append(ps, player(i, 2, 30+i))
		}
		return ps
	}
	tests := []struct {
		name  string
		setup func(ps []bundle.Player) []bundle.Player
		fouls []int
		want  [5]int
	}{
		{"record order", nil, nil, [5]int{1, 2, 3, 4, 5}},
		{"a hurt player who did not dress is picked", func(ps []bundle.Player) []bundle.Player {
			ps[4].InjuryGames = 45 // pid 3
			return ps
		}, nil, [5]int{1, 2, 3, 4, 5}},
		{"the last record of the team before is picked first", func(ps []bundle.Player) []bundle.Player {
			return append(ps, player(70, 1, 30), player(69, 1, 29))
		}, nil, [5]int{70, 1, 2, 3, 4}},
		{"a blank record is passed over", func(ps []bundle.Player) []bundle.Player {
			ps[2].Name = "" // pid 1
			return ps
		}, nil, [5]int{2, 3, 4, 5, 6}},
		{"record 44 is read and record 45 is not", nil, []int{1, 2, 3}, [5]int{4, 5, 6, 8, 0}},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			ps := base()
			if tc.setup != nil {
				ps = tc.setup(ps)
			}
			tm := newTeamState(ps, 2, true)
			for _, pid := range tc.fouls {
				tm.fouls[pid] = subSweepFoulOut
			}
			if got := tm.rosterOrderPicks(); got != tc.want {
				t.Fatalf("picks = %v, want %v", got, tc.want)
			}
		})
	}
}

// A player who did not dress stands on the floor with no rates and no energy,
// and gets no minutes. JSB prints no box line for him.
func TestRefillUndressedPlayerHasNoRates(t *testing.T) {
	ps := make([]bundle.Player, 0, 6)
	for i := 1; i <= 6; i++ {
		ps = append(ps, bundle.Player{
			PID: i, Name: "P", TeamID: 1, Ordinal: i, DCCanPlayInGame: 1,
			Stamina: 30, RealLifeMIN: 2000, DF0: 4, D90: 9, DefAST48: 3, STL: 50, OD: 7,
		})
	}
	ps[1].InjuryGames = 45
	tm := newTeamState(ps, 1, false)
	tm.applySweepPicks(tm.rosterOrderPicks(), 1, 600, func(result.Event) {})

	hurt, ok := tm.playerAtSlot(2)
	if !ok || hurt.PID != 2 {
		t.Fatalf("slot 2 holds %d, want the hurt player 2", hurt.PID)
	}
	if hurt.DF0 != 0 || hurt.D90 != 0 || hurt.DefAST48 != 0 || hurt.STL != 0 || hurt.RealLifeMIN != 0 || hurt.energy != 0 {
		t.Errorf("hurt player kept a rate: %+v", hurt)
	}
	if hurt.OD != 7 {
		t.Errorf("OD = %d, want his own 7", hurt.OD)
	}
	tm.drainAndRecover(90)
	tm.finalizeMinutes()
	if got := tm.box(2).GameMIN; got != 0 {
		t.Errorf("hurt player has %d minutes, want 0", got)
	}
	if got := tm.box(1).GameMIN; got != 1 {
		t.Errorf("dressed player has %d minutes, want 1", got)
	}
	if ps[1].DF0 != 4 {
		t.Error("the caller's player was changed")
	}
}
