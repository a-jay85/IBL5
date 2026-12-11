package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// A team dresses its first twelve players who can play, in the order given. A
// player who sits, is hurt or has under 72 real-life minutes takes no spot.
func TestGameRosterDressesFirstTwelve(t *testing.T) {
	players := []bundle.Player{
		{PID: 101, TeamID: 1, RealLifeMIN: 900},
		{PID: 102, TeamID: 1, RealLifeMIN: 900, DCCanPlayInGame: 1, InjuryGames: 3},
		{PID: 103, TeamID: 1, RealLifeMIN: 71, DCCanPlayInGame: 1},
		{PID: 104, TeamID: 2, RealLifeMIN: 900, DCCanPlayInGame: 1},
	}
	for pid := 1; pid <= 15; pid++ {
		players = append(players, bundle.Player{PID: pid, TeamID: 1, RealLifeMIN: 72, DCCanPlayInGame: 1})
	}
	roster := GameRoster(players, 1)
	if len(roster) != 12 {
		t.Fatalf("roster has %d players, want 12", len(roster))
	}
	for i, p := range roster {
		if p.PID != i+1 {
			t.Errorf("roster spot %d is player %d, want %d", i, p.PID, i+1)
		}
	}
	if got := GameRoster(players, 2); len(got) != 1 || got[0].PID != 104 {
		t.Errorf("team 2 roster is %v, want player 104 alone", got)
	}
}
