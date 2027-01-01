package sim

import (
	"reflect"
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
			Stamina: 30, RealLifeMIN: 2000, RealLifeGP: 80, DF0: 4, D90: 9, D64: 480, DefAST48: 3, DE0: 3,
			RealLifeFGA: 900, RealLife3GA: 200, RealLifeSTL: 90, RealLifeTVR: 120, STL: 50, TVR: 50, FGA: 50, FGP: 50,
			OD: 7, MatchupRating: 80, Clutch: 3, Consistency: 4, DF8: 2,
		})
	}
	ps[1].InjuryGames = 45
	tm := newTeamState(ps, 1, false)
	tm.applySweepPicks(tm.rosterOrderPicks(), 1, 600, func(result.Event) {})

	hurt, ok := tm.playerAtSlot(2)
	if !ok || hurt.PID != 2 {
		t.Fatalf("slot 2 holds %d, want the hurt player 2", hurt.PID)
	}
	if hurt.DF0 != 0 || hurt.DefAST48 != 0 || hurt.energy != 0 {
		t.Errorf("hurt player kept a rate: %+v", hurt)
	}
	// The sim's own rate reads, so a rating stand-in shows up as a rate.
	rookie := hurt
	rookie.Player = withoutRates(bundle.Player{STL: 50, TVR: 50, FGA: 50, FGP: 50})
	for _, p := range []onCourt{hurt, rookie} {
		for name, got := range map[string]float64{
			"steal": stealRollSTL(p), "career steal": stlRate(p), "steal-roll turnover": stealRollTOV(p),
			"turnover": tovRate(p), "2pt attempt": twoPARate(p), "2pt weight": twoPtBucketWeight(p),
			"3pt weight": threePtBucketWeight(p), "3pt attempt": threePARate(p), "2pt make": computeD64Base(p),
			"putback make": putbackValue2pt(p), "free throw": shotValueFT(p),
		} {
			if got != 0 {
				t.Errorf("%s rate = %v, want 0", name, got)
			}
		}
	}
	if hurt.OD != 7 || hurt.MatchupRating != 80 || hurt.Clutch != 3 || hurt.Consistency != 4 || hurt.DF8 != 2 {
		t.Errorf("hurt player lost one of his own ratings: %+v", hurt)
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

// Made-up record numbers are in pid order, not JSB's record order. The refill
// then uses the game roster, so a player the GM sat stays off the floor.
func TestRefillIgnoresStandInRecordNumbers(t *testing.T) {
	ps := make([]bundle.Player, 0, 7)
	for i := 1; i <= 7; i++ {
		ps = append(ps, bundle.Player{PID: i, Name: "P", TeamID: 1, DCCanPlayInGame: 1, Stamina: 30, RealLifeMIN: 2000})
	}
	ps[0].DCCanPlayInGame = 0
	ps[2].InjuryGames = 9
	tm := newTeamState(withStandInOrdinals(ps), 1, true)
	if got, want := tm.rosterOrderPicks(), [5]int{2, 4, 5, 6, 7}; got != want {
		t.Fatalf("picks = %v, want %v", got, want)
	}
	if len(tm.undressed) != 0 {
		t.Errorf("undressed = %v, want none", tm.undressed)
	}
}

// An undressed player's stats count in the total of the team he is playing for
// and in no player line. Player 70 dresses for team 1 and is also picked by team
// 2's refill, so each stat follows the team on the event.
func TestUndressedStatsCountOnlyInTeamTotal(t *testing.T) {
	visitor := rosterMeta{teamID: 1, players: []playerMeta{{PID: 70, GameMIN: 20}}}
	home := rosterMeta{
		teamID: 2, isHome: true,
		players:   []playerMeta{{PID: 1, GameMIN: 30}, {PID: 2}},
		undressed: map[int]bool{2: true, 70: true},
	}
	events := []result.Event{
		{Kind: result.EventTurnover, TeamID: 2, PlayerID: 70},
		{Kind: result.EventTurnover, TeamID: 1, PlayerID: 70},
		{Kind: result.EventFoul, TeamID: 2, PlayerID: 2},
		{Kind: result.EventRebound, TeamID: 2, PlayerID: 2},
		{Kind: result.EventSteal, TeamID: 1, PlayerID: 70, DefenderID: 2},
		{Kind: result.EventBlock, TeamID: 1, PlayerID: 70, DefenderID: 70},
		{Kind: result.EventShotMake, Period: 1, TeamID: 2, PlayerID: 1, AssistID: 70, ShotType: result.ShotTwoPoint},
		{Kind: result.EventFreeThrow, Period: 1, TeamID: 2, PlayerID: 70, FTAttempts: 2, FTMade: 1},
	}
	players, teams := aggregateBoxes(events, visitor, home)
	wantPlayers := []result.PlayerBox{
		{PID: 70, GameMIN: 20, GameTOV: 1},
		{PID: 1, GameMIN: 30, Game2GM: 1},
		{PID: 2},
	}
	if !reflect.DeepEqual(players, wantPlayers) {
		t.Errorf("player rows = %+v, want %+v", players, wantPlayers)
	}
	wantTeams := []result.TeamBox{
		{TeamID: 1, GameTOV: 1, OT: []int{}},
		{
			TeamID: 2, IsHome: true, Q1: 3, OT: []int{}, Game2GM: 1, GameFTM: 1, GameFTA: 2, GameDRB: 1,
			GameAST: 1, GameSTL: 1, GameTOV: 1, GameBLK: 1, GamePF: 1,
		},
	}
	if !reflect.DeepEqual(teams, wantTeams) {
		t.Errorf("team rows = %+v, want %+v", teams, wantTeams)
	}
}

// Over a season with real record numbers, a row with no minutes carries no
// stats, and each team's quarters add up to the points in its totals.
func TestSeasonBoxesHoldWithUndressedPlayers(t *testing.T) {
	err := RunSeason(multiDateBundle(t), seasonSeed, func(g result.GameResult) error {
		for _, p := range g.PlayerBoxes {
			if zero := (result.PlayerBox{PID: p.PID, Pos: p.Pos}); p.GameMIN == 0 && p != zero {
				t.Errorf("row with no minutes has stats: %+v", p)
			}
		}
		for _, tb := range g.TeamBoxes {
			got := tb.Q1 + tb.Q2 + tb.Q3 + tb.Q4
			for _, ot := range tb.OT {
				got += ot
			}
			if want := 2*tb.Game2GM + 3*tb.Game3GM + tb.GameFTM; got != want {
				t.Errorf("team %d quarters add to %d, totals to %d", tb.TeamID, got, want)
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}
