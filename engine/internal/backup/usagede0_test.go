package backup

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

func usageTestPlayer(team, min, tov, stl, reb, orb, to, canPlay int) PlrPlayer {
	return PlrPlayer{
		TeamID: team, Confidence: 5, Conditioning: 100,
		RealLifeGP: 70, RealLifeMIN: min,
		RealLifeFGM: 300, RealLifeFGA: 650, RealLifeFTM: 100, RealLifeFTA: 130,
		RealLife3GM: 40, RealLife3GA: 110,
		RealLifeORB: orb, RealLifeREB: reb, RealLifeAST: 200, RealLifeSTL: stl,
		RealLifeTVR: tov, RealLifeBLK: 20, RealLifePF: 150,
		RatingTO: to, CanPlayInGame: canPlay,
	}
}

// TestUsageDE0GameRoster checks that the team block sums only the players
// with CanPlayInGame set, and that players off the game roster or with no
// minutes keep DE0 at 0.
func TestUsageDE0GameRoster(t *testing.T) {
	lr := &bundle.LeagueRate48{PF: 4.1, TOV: 3.2, FTA: 5.9}
	players := []PlrPlayer{
		usageTestPlayer(1, 2000, 120, 80, 400, 90, 8, 1),
		usageTestPlayer(1, 1500, 90, 60, 300, 70, 5, 1),
		usageTestPlayer(1, 1800, 150, 30, 700, 250, 3, 0),
		usageTestPlayer(1, 0, 0, 0, 0, 0, 6, 1),
	}
	got := usageDE0(players, lr)

	lg := compositeLeague{Foul: leagueFoulTable{PF48: lr.PF, TOV48: lr.TOV, FTA48: lr.FTA}}
	team := teamCompositesFor([]seasonLine{
		plrSeasonLine(players[0]), plrSeasonLine(players[1]), plrSeasonLine(players[3]),
	}, lg)
	for i := 0; i < 2; i++ {
		first := seasonCompositesFor(seasonComposites{}, plrSeasonLine(players[i]), lg)
		want := usageShrink(first, players[i].RatingTO, team).DE0
		if math.Float64bits(got[i]) != math.Float64bits(want) {
			t.Errorf("player %d: DE0 %v, want %v", i, got[i], want)
		}
		if !(got[i] > 0 && got[i] < first.DE0) {
			t.Errorf("player %d: DE0 %v should shrink the first-pass %v", i, got[i], first.DE0)
		}
	}
	if got[2] != 0 || got[3] != 0 {
		t.Errorf("off-roster or no-minutes DE0 = %v, %v; want 0", got[2], got[3])
	}
	for i, v := range usageDE0(players, nil) {
		if v != 0 {
			t.Errorf("player %d: DE0 %v with no league table, want 0", i, v)
		}
	}
}
