package sim

import (
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// loadFixtureBundle reads testdata/bundle.json the way TestGolden does.
func loadFixtureBundle(t *testing.T) bundle.Bundle {
	t.Helper()
	in, err := os.ReadFile(filepath.Join("testdata", "bundle.json"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	b, err := bundle.Decode(in)
	if err != nil {
		t.Fatalf("decode fixture: %v", err)
	}
	return b
}

// TestGameStartPassZeroConfidenceDraw pins what a confidence of 0 does to the
// settings draw. The normal sim has no confidence column, so every player's
// confidence is 0 and his Ball draw is scaled to 0. The pinned values were
// captured from the unchanged code.
func TestGameStartPassZeroConfidenceDraw(t *testing.T) {
	b := loadFixtureBundle(t)
	r := rng.New(1988)
	got, err := GameStartPass(b.Players, b.Schedule[0], map[int]int{}, r)
	if err != nil {
		t.Fatalf("GameStartPass: %v", err)
	}
	if len(got) != 10 {
		t.Fatalf("settings for %d players, want 10", len(got))
	}
	for pid, d := range got {
		if d.Ball != 0 {
			t.Errorf("player %d Ball = %v at confidence 0, want 0", pid, d.Ball)
		}
	}
	if next := r.Raw(); next != 23218 {
		t.Errorf("next raw draw = %d, want %d", next, 23218)
	}
}

func TestSeasonPracticeKeepsRatingsAndInjuries(t *testing.T) {
	pr := NewSeason(SeasonInputs{Players: []bundle.Player{
		{PID: 1, TeamID: 1, DCCanPlayInGame: 1, DF8: 2},
		{PID: 2, TeamID: 1, DF8: 3},
		{PID: 3, TeamID: 2, DCCanPlayInGame: 1, DF8: 4, InjuryGames: 5},
		{PID: 4, TeamID: 3, DCCanPlayInGame: 1, DF8: 5},
	}, Ratings: map[int]int{1: 20, 2: 20, 3: 20, 4: 20}})
	pr.healed = 2
	pr.addGame(result.GameResult{
		VisitorTeamID: 1, HomeTeamID: 2,
		Injuries: []result.Injury{{PID: 1, GamesMissed: 4}},
	}, pr.players)
	// Only PID 1 was on a game roster: 2 sat out, 3 is hurt, 4 did not play.
	if want := map[int]int{1: 2, 2: 20, 3: 20, 4: 20}; !reflect.DeepEqual(pr.ratings, want) {
		t.Errorf("ratings = %v, want %v", pr.ratings, want)
	}
	// 4 games from now is 6 from the save, 2 healed games back.
	var games []int
	for _, p := range pr.players {
		games = append(games, p.InjuryGames)
	}
	if want := []int{6, 0, 5, 0}; !reflect.DeepEqual(games, want) {
		t.Errorf("games left from the save = %v, want %v", games, want)
	}
}

// TestSeasonPracticeKeepsTheRatingOfAnUndressedPlayer fills one team with a man
// more than JSB dresses. He sits, so he keeps the rating he had.
func TestSeasonPracticeKeepsTheRatingOfAnUndressedPlayer(t *testing.T) {
	const dressed = 12
	var players []bundle.Player
	ratings, want := map[int]int{}, map[int]int{}
	for pid := 1; pid <= dressed+1; pid++ {
		players = append(players, bundle.Player{PID: pid, TeamID: 1, Ordinal: pid, DCCanPlayInGame: 1, DF8: 5})
		ratings[pid], want[pid] = 8, 5
	}
	want[dressed+1] = 8
	pr := NewSeason(SeasonInputs{Players: players, Ratings: ratings})
	pr.addGame(result.GameResult{VisitorTeamID: 2, HomeTeamID: 1}, players)
	if !reflect.DeepEqual(pr.ratings, want) {
		t.Errorf("ratings = %v, want %v", pr.ratings, want)
	}
}

// TestSeasonCarriesToTheNextDay restores one day's state into a new Season, as
// two runs on the same .plr do. Only the healthy player takes a roll the next
// day: 2 and 3 are still out.
func TestSeasonCarriesToTheNextDay(t *testing.T) {
	plr := []bundle.Player{
		{PID: 1, Name: "x", Ordinal: 1},
		{PID: 2, Name: "x", Ordinal: 2, InjuryGames: 9},
		{PID: 3, Name: "x", Ordinal: 3},
	}
	ratings := map[int]int{1: 20, 2: 20, 3: 20}
	pr := NewSeason(SeasonInputs{Players: plr, Ratings: ratings})
	pr.healed = 2
	pr.players[2].InjuryGames = 6
	pr.ratings[1] = 4

	next := NewSeason(SeasonInputs{Players: plr, Ratings: ratings})
	next.Restore(pr.State())
	if !reflect.DeepEqual(next, pr) {
		t.Errorf("next day starts with %+v, want %+v", next, pr)
	}
	rep, err := rng.NewReplay([]int{rng.RawMax})
	if err != nil {
		t.Fatal(err)
	}
	next.run(3, rep)
	if n := len(rep.Draws()); n != 1 {
		t.Errorf("%d rolls the next day, want 1", n)
	}
}

func TestSeasonPracticeRunSitsItsInjuriesOut(t *testing.T) {
	pr := NewSeason(SeasonInputs{Players: []bundle.Player{{PID: 7, Name: "x", Ordinal: 1}}, Ratings: map[int]int{7: 20000}})
	r := rng.New(48)
	pr.run(3, r) // a rating past the die always hurts
	if pr.healed != 3 || pr.players[0].InjuryGames <= 3 {
		t.Errorf("healed %d, games left from the save %d: want 3, and more than 3", pr.healed, pr.players[0].InjuryGames)
	}
}

// TestSeasonConditionRollsTheHealedPlayer checks that the roll of a player who
// heals is kept for the next day, and that the next league date drops it. The
// two draws are JSB's for player 2981 after day 5 of recording
// rec-20261210-2324, whose day 7 rebound pick needs the 98.
func TestSeasonConditionRollsTheHealedPlayer(t *testing.T) {
	pr := NewSeason(SeasonInputs{
		Players:       []bundle.Player{{PID: 2981, InjuryGames: 3}, {PID: 1}},
		RealLifeGames: map[int]int{2981: 66},
		SeasonGames:   80,
	})
	r, err := rng.NewReplay([]int{27096, 25715})
	if err != nil {
		t.Fatal(err)
	}
	pr.healed = 3
	pr.condition(3, r)
	if got, want := pr.State().Conditioning, map[int]int{2981: 98}; !reflect.DeepEqual(got, want) {
		t.Errorf("conditioning after the heal date = %v, want %v", got, want)
	}
	pr.condition(4, r)
	if got := pr.State().Conditioning; len(got) != 0 {
		t.Errorf("the next league date leaves conditioning %v, want none", got)
	}
}

// TestSeasonConditioningRollReadsRealLifeGames checks the two players who heal
// after day 33 of recording rec-20261210-2324. JSB takes three draws there.
// Player 6882 has 40 season games and 25 real-life ones, and day 36's rebound
// pick needs 6882 below full condition.
func TestSeasonConditioningRollReadsRealLifeGames(t *testing.T) {
	pr := NewSeason(SeasonInputs{
		Players:       []bundle.Player{{PID: 6882, InjuryGames: 19}, {PID: 5269, InjuryGames: 19}},
		RealLifeGames: map[int]int{6882: 25, 5269: 70},
		SeasonGames:   80,
	})
	r, err := rng.NewReplay([]int{16322, 27544, 16617})
	if err != nil {
		t.Fatal(err)
	}
	pr.condition(19, r)
	if a, b := pr.conditioning[6882], pr.conditioning[5269]; a != 99 || b != 100 {
		t.Errorf("conditioning %d and %d, want 99 and 100", a, b)
	}
	if n := len(r.Draws()); n != 3 {
		t.Errorf("%d draws, want 3", n)
	}
}

// A hurt player and one held out of the game take no confidence row, so the
// next player gets their slot's rolls.
func TestSeasonConfidenceSkipsPlayersOffTheGameRoster(t *testing.T) {
	row := ConfidenceRow{Confidence: 5, Games: 10, Minutes: 300, BaseGames: 80, BaseMinutes: 800, ResultRating: 5}
	c := seasonConfidence{
		1: {{PID: 1, Row: row}, {PID: 2, Row: row}, {PID: 3, Row: row}},
		2: {{PID: 4, Row: row}},
	}
	// The first slot's result roll is 1, which a rating of 5 covers. Every other
	// roll is the highest it can be.
	values := make([]int, ConfidencePassDraws)
	for i := 1; i < len(values); i++ {
		values[i] = rng.RawMax
	}
	r, err := rng.NewReplay(values)
	if err != nil {
		t.Fatal(err)
	}
	c.addGame(result.GameResult{
		VisitorTeamID: 1, HomeTeamID: 2,
		TeamBoxes:   []result.TeamBox{{Q1: 20}, {IsHome: true, Q1: 10}},
		PlayerBoxes: []result.PlayerBox{{PID: 3, GameMIN: 30}},
	}, []bundle.Player{
		{PID: 1, TeamID: 1, DCCanPlayInGame: 1, InjuryGames: 4},
		{PID: 2, TeamID: 1},
		{PID: 3, TeamID: 1, DCCanPlayInGame: 1},
		{PID: 4, TeamID: 2, DCCanPlayInGame: 1},
	}, r)
	for pid, want := range map[int]int{1: 5, 2: 5, 3: 6, 4: 5} {
		if got := c.state()[pid].Confidence; got != want {
			t.Errorf("player %d has confidence %d, want %d", pid, got, want)
		}
	}
	if got := c.state()[3]; got.Games != 11 || got.Minutes != 330 {
		t.Errorf("player 3's season line is %d games and %d minutes, want 11 and 330", got.Games, got.Minutes)
	}
}

// TestSeasonTradesOpen: trades close from March on, for both date forms, and a
// date that does not parse keeps them open.
func TestSeasonTradesOpen(t *testing.T) {
	for date, want := range map[string]bool{
		"11-02": true, "12-31": true, "01-15": true, "02-28": true, "03-01": false, "04-20": false,
		"2027-02-28": true, "2027-03-01": false, "2026-11-02": true, "2027-04-20": false,
		"bad": true, "": true, "ab-cd": true,
	} {
		if got := TradesOpen(date); got != want {
			t.Errorf("TradesOpen(%q) = %v, want %v", date, got, want)
		}
	}
}

func TestSeasonOpeningSeriesIsEachRoundsFirst(t *testing.T) {
	playoff := func(visitor, home int, date string) bundle.Game {
		return bundle.Game{VisitorTeamID: visitor, HomeTeamID: home, Date: date, GameType: bundle.GameTypePlayoff}
	}
	games := []bundle.Game{
		{VisitorTeamID: 3, HomeTeamID: 4, Date: "06-20", GameType: bundle.GameTypeRegular}, // a regular game starts no series
		playoff(1, 2, "10-01"), playoff(3, 4, "10-01"),
		playoff(2, 1, "10-02"), playoff(4, 3, "10-02"),
		playoff(3, 1, "10-03"),
	}
	want := map[Matchup]bool{{1, 2}: true, {1, 3}: true}
	if got := OpeningSeries(games); !reflect.DeepEqual(got, want) {
		t.Errorf("openers = %v, want %v", got, want)
	}
}

// TestSeasonKeepsCutLines cuts one player's record, keeps it, and checks the
// line reaches the other list and survives a State and Restore round trip.
func TestSeasonKeepsCutLines(t *testing.T) {
	cut := []bundle.Player{
		{PID: 1, RealLifeFGM: 9},
		{PID: 7, RealLifeFGM: 465, RealLifeFGA: 960, RealLifeREB: 395, RealLifePF: 127, OO: 6, TD: 3},
	}
	other := []bundle.Player{{PID: 7, RealLifeFGM: 478, RealLifeFGA: 966, OO: 7, TD: 4}}
	pr := &Season{}
	pr.keepLine(7, cut, other)
	pr.keepLine(99, cut, other) // no such player: nothing kept

	if got, want := StatLineOf(other[0]), StatLineOf(cut[1]); got != want {
		t.Fatalf("other list = %+v, want %+v", got, want)
	}
	if len(pr.lines) != 1 {
		t.Fatalf("kept %d lines, want 1", len(pr.lines))
	}
	next := &Season{}
	next.Restore(pr.State())
	if next.lines[7] != pr.lines[7] {
		t.Fatalf("restored line = %+v, want %+v", next.lines[7], pr.lines[7])
	}
}
