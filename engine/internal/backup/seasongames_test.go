package backup

import "testing"

// TestLeagueSeasonGames checks that the season length is the most real-life
// games any player in the league table played, whatever his team.
func TestLeagueSeasonGames(t *testing.T) {
	player := func(record, gp, minutes int, name string) PlrPlayer {
		return PlrPlayer{RecordIndex: record, Name: name, RealLifeGP: gp, RealLifeMIN: minutes}
	}
	base := []PlrPlayer{player(1, 78, 2000, "a"), player(40, 73, 1825, "b")}
	for _, tc := range []struct {
		name  string
		extra []PlrPlayer
		want  int
	}{
		{"most games in the league", nil, 78},
		{"one player on another team raises it", []PlrPlayer{player(219, 82, 820, "c")}, 82},
		{"the last scanned record counts", []PlrPlayer{player(leagueShotBaselineMaxRecordIndex, 81, 820, "c")}, 81},
		{"a record past the scan does not", []PlrPlayer{player(leagueShotBaselineMaxRecordIndex+1, 82, 820, "c")}, 78},
		{"a nameless record does not", []PlrPlayer{player(3, 82, 820, " ")}, 78},
		{"two minutes a game is too few", []PlrPlayer{player(3, 82, 164, "c")}, 78},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := LeagueSeasonGames(append(base[:2:2], tc.extra...)); got != tc.want {
				t.Errorf("LeagueSeasonGames = %d, want %d", got, tc.want)
			}
		})
	}
	if got := LeagueSeasonGames(nil); got != 1 {
		t.Errorf("LeagueSeasonGames with no players = %d, want 1", got)
	}
}

// TestToBundleInjuryRatingReadsSeasonGames checks that one durable player lifts
// a teammate's injury rating. The season line is player 3559's in the 2007-08
// league, whom JSB hurt on a roll of 2 in recording rec-20261216-0539, day 4:
// that takes a rating of 4 or more. The 82-game player is on another team.
func TestToBundleInjuryRatingReadsSeasonGames(t *testing.T) {
	hurt := PlrPlayer{
		PID: 3559, RecordIndex: 242, Name: "a", TeamID: 9, Confidence: 8, Conditioning: 100,
		RealLifeGP: 73, RealLifeMIN: 1825, RealLifeFGA: 1401, RealLifeFTA: 313, RealLifeTVR: 242,
	}
	durable := PlrPlayer{PID: 6368, RecordIndex: 219, Name: "b", TeamID: 8, RealLifeGP: 82, RealLifeMIN: 820}
	b, err := ToBundle([]PlrPlayer{hurt, durable}, []SchGame{{VisitorTeamID: 8, HomeTeamID: 9, Month: 11, Day: 4}}, AssembleOptions{})
	if err != nil {
		t.Fatal(err)
	}
	rating := 0
	for _, p := range b.Players {
		if p.PID == hurt.PID {
			rating = p.DF8
		}
	}
	if rating < 4 {
		t.Errorf("DF8 = %d, want at least 4", rating)
	}
}
