package sim

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"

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
// Fix 6626bbddd: trades close from March on.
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
// Fix e1c08290f: cut records stay on the season player across games.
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

// seasonSeed is the seed of the normal-sim season tests. 1988 passes all three
// carry-state tests (practice injuries, sitting out, confidence), so no seed
// scan was needed.
const seasonSeed = 1988

// practiceTestRating is the injury rating (DF8) of every player in
// multiDateBundle. The stand-in a rating-only bundle gets is 2 to 5, a chance
// of about 0.02% per practice roll, so no practice injury would ever happen. A
// rating of 100 or more hurts so many players that a team runs short of five.
const practiceTestRating = 60

// multiDateBundle is the fixture bundle with a longer schedule: 24 league dates
// from 2026-11-01, 2 league dates after the trade deadline (2027-03-02 and
// 2027-03-03), then 3 playoff dates from 2027-04-20. Each date is one game
// between the bundle's two teams, with the home side alternating by date.
//
// The fixture players carry no league record order, real-life line or
// intangibles rating, and the normal sim has no column for them, so each carries
// a stand-in here: an Ordinal (the practice roll skips Ordinal 0), a real-life
// line (the conditioning roll and the minutes check read it) and Intangibles 9,
// the rating that lets a confidence rise (a rise needs a minutes roll above 9).
func multiDateBundle(t *testing.T) bundle.Bundle {
	t.Helper()
	b := loadFixtureBundle(t)
	if len(b.Teams) < 2 {
		t.Fatalf("fixture has %d teams, want 2", len(b.Teams))
	}
	a, c := b.Teams[0].TeamID, b.Teams[1].TeamID
	// RunSeason stops when a team falls below five healthy players, so each team
	// carries three more copies of its players as bench depth.
	starters := slices.Clone(b.Players)
	for n := 1; n <= 3; n++ {
		for _, p := range starters {
			p.PID += 1000 * n
			p.Name += fmt.Sprintf(" bench %d", n)
			b.Players = append(b.Players, p)
		}
	}
	inTeam := map[int]int{}
	for i := range b.Players {
		// A record sits in its team's block of teamSlots records.
		inTeam[b.Players[i].TeamID]++
		b.Players[i].Ordinal = (b.Players[i].TeamID-1)*teamSlots + inTeam[b.Players[i].TeamID]
		b.Players[i].RealLifeGP = 82 - 3*(i%(2*len(starters)))
		b.Players[i].RealLifeMIN = 12 * b.Players[i].RealLifeGP
		b.Players[i].Intangibles = 9
		b.Players[i].DF8 = practiceTestRating
	}
	b.Schedule = nil
	add := func(day time.Time, typ bundle.GameType) {
		g := bundle.Game{HomeTeamID: a, VisitorTeamID: c, Date: day.Format("2006-01-02"), GameType: typ}
		if len(b.Schedule)%2 == 1 {
			g.HomeTeamID, g.VisitorTeamID = c, a
		}
		b.Schedule = append(b.Schedule, g)
	}
	start := time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC)
	for d := 0; d < 24; d++ {
		add(start.AddDate(0, 0, d), bundle.GameTypeRegular)
	}
	add(time.Date(2027, 3, 2, 0, 0, 0, 0, time.UTC), bundle.GameTypeRegular)
	add(time.Date(2027, 3, 3, 0, 0, 0, 0, time.UTC), bundle.GameTypeRegular)
	for d := 0; d < 3; d++ {
		add(time.Date(2027, 4, 20+d, 0, 0, 0, 0, time.UTC), bundle.GameTypePlayoff)
	}
	return b
}

// seasonStep is one played game and the season right after it.
type seasonStep struct {
	gr    result.GameResult
	state SeasonState
	heal  int
}

// playSeasonSteps runs runSeason and records every game with the state after it.
func playSeasonSteps(t *testing.T, b bundle.Bundle, seed uint64) []seasonStep {
	t.Helper()
	heals, err := scheduleHeals(b.Schedule)
	if err != nil {
		t.Fatal(err)
	}
	var steps []seasonStep
	err = runSeason(b, rng.New(seed), func(s *Season, gr result.GameResult) error {
		st := s.State()
		st.Conditioning = maps.Clone(st.Conditioning)
		steps = append(steps, seasonStep{gr: gr, state: st, heal: heals[len(steps)]})
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	return steps
}

// seasonLines is every game of a RunSeason as one JSON line.
func seasonLines(t *testing.T, b bundle.Bundle, seed uint64) [][]byte {
	t.Helper()
	var lines [][]byte
	err := RunSeason(b, seed, func(gr result.GameResult) error {
		line, err := json.Marshal(gr)
		if err != nil {
			return err
		}
		lines = append(lines, append(line, '\n'))
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	return lines
}

func TestRunSeasonRollsPracticeInjuries(t *testing.T) {
	b := multiDateBundle(t)
	steps := playSeasonSteps(t, b, seasonSeed)
	for k, s := range steps {
		// A playoff round's first series has its own roll, so only a league date
		// shows the one that follows the trades.
		if s.heal == 0 || b.Schedule[k].GameType == bundle.GameTypePlayoff {
			continue
		}
		inGame := map[int]bool{}
		for _, in := range s.gr.Injuries {
			inGame[in.PID] = true
		}
		for pid := range s.state.Games {
			// Newly hurt after this date's last game, and not by the game itself:
			// only the practice roll that follows it could have done it.
			if k > 0 && steps[k-1].state.Games[pid] > 0 {
				continue
			}
			if !inGame[pid] {
				return
			}
		}
	}
	t.Error("no player was hurt after a date's last game by a roll the game did not list")
}

func TestRunSeasonSitsOutUntilHealed(t *testing.T) {
	steps := playSeasonSteps(t, multiDateBundle(t), seasonSeed)
	sat, back := 0, 0
	hurt := map[int]bool{}
	for k := 0; k+1 < len(steps); k++ {
		st := steps[k].state
		minutes, _, _ := boxMinutes(steps[k+1].gr)
		for pid, games := range st.Games {
			if games <= st.Healed+st.PlayoffHealed {
				continue
			}
			hurt[pid] = true
			sat++
			if minutes[pid] != 0 {
				t.Errorf("game %d: player %d is out until game count %d (healed %d) but played %d minutes", k+1, pid, games, st.Healed+st.PlayoffHealed, minutes[pid])
			}
		}
		for pid := range hurt {
			if st.Games[pid] <= st.Healed+st.PlayoffHealed && minutes[pid] > 0 {
				back++
				delete(hurt, pid)
			}
		}
	}
	if sat == 0 {
		t.Error("no player sat out a game")
	}
	if back == 0 {
		t.Error("no hurt player played again after his injury healed")
	}
}

func TestRunSeasonMovesConfidence(t *testing.T) {
	steps := playSeasonSteps(t, multiDateBundle(t), seasonSeed)
	first, last := steps[0].state.Confidence, steps[len(steps)-1].state.Confidence
	for pid, l := range last {
		if l.Confidence != first[pid].Confidence {
			return
		}
	}
	t.Error("no player's confidence differs between the first and last game")
}

// Fix ba19df04d: a player who heals on a date gets a conditioning roll from 91 to 100.
func TestRunSeasonRollsConditionOnHeal(t *testing.T) {
	b := multiDateBundle(t)
	steps := playSeasonSteps(t, b, seasonSeed)
	rolled := 0
	for k, s := range steps {
		// Only a league date counts: a playoff date's heal rolls its own.
		if b.Schedule[k].GameType == bundle.GameTypePlayoff {
			continue
		}
		for pid, c := range s.state.Conditioning {
			rolled++
			if c < 91 || c > 100 {
				t.Errorf("game %d: player %d conditioning %d, want 91 to 100", k, pid, c)
			}
			if k == 0 || steps[k-1].state.Games[pid] == 0 {
				t.Errorf("game %d: player %d has a conditioning roll but was not hurt before", k, pid)
			}
		}
	}
	if rolled == 0 {
		t.Error("no hurt player healed with a conditioning roll")
	}
}

// Fix f17e9e1ef: the conditioning roll reads each player's real-life games.
func TestNewBundleSeasonConditionsFromRealLifeGames(t *testing.T) {
	roll := func(realLifeGames int) int {
		b := bundle.Bundle{Players: []bundle.Player{{PID: 1, TeamID: 1, Ordinal: 1, RealLifeGP: realLifeGames, InjuryGames: 1}}}
		s := newBundleSeason(b)
		s.condition(1, rng.New(7))
		c, ok := s.State().Conditioning[1]
		if !ok {
			t.Fatalf("GP %d: no conditioning roll for the healed player", realLifeGames)
		}
		return c
	}
	if got := roll(82); got != 100 {
		t.Errorf("82 real-life games: conditioning %d, want 100", got)
	}
	r := rng.New(7)
	r.Raw()
	if got, want := roll(0), partCondition(r.Raw()); got != want {
		t.Errorf("0 real-life games: conditioning %d, want %d", got, want)
	}
}

// Fix 9ffebedda: the normal sim applies the depth-chart settings draws.
//
// DCOf 3 and DCDf 1 each take a rebound draw (a setting of 2 takes none), and
// DCBh with a confidence of 5 gives the ball-handling draw a size.
func TestSeasonPlayGameAppliesSettingsDraws(t *testing.T) {
	b := loadFixtureBundle(t)
	for i := range b.Players {
		b.Players[i].DCOf, b.Players[i].DCDf, b.Players[i].DCBh, b.Players[i].DCOi = 3, 1, 2, 1
	}
	g := b.Schedule[0]
	clone := func() bundle.Bundle {
		c := b
		c.Players = slices.Clone(b.Players)
		return c
	}
	one := func(c bundle.Bundle) bundle.Bundle {
		c.Schedule = []bundle.Game{g}
		return c
	}

	// Confidence 5 for everyone, so the Ball draws are not scaled to 0.
	season := newBundleSeason(clone())
	st := SeasonState{Confidence: map[int]ConfidenceLine{}}
	for _, p := range b.Players {
		st.Confidence[p.PID] = ConfidenceLine{Confidence: 5}
	}
	season.Restore(st)
	confidence := season.ConfidenceByPID()
	a, err := season.PlayGame(clone(), g, rng.New(5), &EnergyRecords{}, 0, false)
	if err != nil {
		t.Fatal(err)
	}

	rb := rng.New(5)
	settings, err := GameStartPass(b.Players, g, confidence, rb)
	if err != nil {
		t.Fatal(err)
	}
	withSettings, err := SimulateWith(one(clone()), 0, Options{RNG: rb, EnergyRecords: &EnergyRecords{}, CutInPlace: true, SettingsDraws: settings})
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(a, withSettings.Games[0]) {
		t.Error("PlayGame differs from GameStartPass then SimulateWith with its settings")
	}

	rc := rng.New(5)
	if _, err := GameStartPass(b.Players, g, confidence, rc); err != nil {
		t.Fatal(err)
	}
	without, err := SimulateWith(one(clone()), 0, Options{RNG: rc, EnergyRecords: &EnergyRecords{}, CutInPlace: true})
	if err != nil {
		t.Fatal(err)
	}
	if reflect.DeepEqual(withSettings.Games[0], without.Games[0]) {
		t.Error("the same game without the settings draws is identical, so the settings change nothing")
	}
}

// Fix aacb1a155: a playoff game leaves the confidence rows alone.
func TestSeasonPlayoffGameSkipsConfidence(t *testing.T) {
	b := loadFixtureBundle(t)
	play := func(typ bundle.GameType) (before, after map[int]ConfidenceLine) {
		g := b.Schedule[0]
		g.GameType = typ
		p := b
		p.Players = slices.Clone(b.Players)
		s := newBundleSeason(p)
		before = s.State().Confidence
		if _, err := s.PlayGame(p, g, rng.New(3), &EnergyRecords{}, 0, false); err != nil {
			t.Fatal(err)
		}
		return before, s.State().Confidence
	}
	before, after := play(bundle.GameTypePlayoff)
	if !reflect.DeepEqual(before, after) {
		t.Errorf("a playoff game changed the confidence rows: %v -> %v", before, after)
	}
	before, after = play(bundle.GameTypeRegular)
	if reflect.DeepEqual(before, after) {
		t.Error("a regular game left the confidence rows unchanged")
	}
}

func TestScheduleHealsCountsLeagueDates(t *testing.T) {
	reg := func(d string) bundle.Game { return bundle.Game{Date: d, GameType: bundle.GameTypeRegular} }
	po := func(d string) bundle.Game { return bundle.Game{Date: d, GameType: bundle.GameTypePlayoff} }
	got, err := scheduleHeals([]bundle.Game{reg("d1"), reg("d1"), reg("d2"), po("p1"), po("p1")})
	if err != nil {
		t.Fatal(err)
	}
	if want := []int{0, 1, 2, 0, 3}; !reflect.DeepEqual(got, want) {
		t.Errorf("heals = %v, want %v", got, want)
	}
}

func TestScheduleHealsRejectsRepeatedDate(t *testing.T) {
	b := bundle.Bundle{Schedule: []bundle.Game{{Date: "d1"}, {Date: "d2"}, {Date: "d1"}}}
	if _, err := scheduleHeals(b.Schedule); err == nil || !strings.Contains(err.Error(), `"d1"`) {
		t.Errorf("scheduleHeals error = %v, want one naming d1", err)
	}
	emitted := 0
	err := RunSeason(b, 1, func(result.GameResult) error { emitted++; return nil })
	if err == nil || !strings.Contains(err.Error(), `"d1"`) {
		t.Errorf("RunSeason error = %v, want one naming d1", err)
	}
	if emitted != 0 {
		t.Errorf("emit called %d times, want 0", emitted)
	}
}

func TestRunSeasonEmptySchedule(t *testing.T) {
	b := loadFixtureBundle(t)
	b.Schedule = nil
	emitted := 0
	if err := RunSeason(b, 1, func(result.GameResult) error { emitted++; return nil }); err != nil {
		t.Fatal(err)
	}
	if emitted != 0 {
		t.Errorf("emit called %d times, want 0", emitted)
	}
}

func TestRunSeasonStopsOnEmitError(t *testing.T) {
	want := errors.New("stop")
	emitted := 0
	err := RunSeason(multiDateBundle(t), seasonSeed, func(result.GameResult) error { emitted++; return want })
	if !errors.Is(err, want) || emitted != 1 {
		t.Errorf("err = %v after %d emits, want %v after 1", err, emitted, want)
	}
}

func TestRunSeasonDeterministic(t *testing.T) {
	b := multiDateBundle(t)
	a, c := seasonLines(t, b, seasonSeed), seasonLines(t, b, seasonSeed)
	if !reflect.DeepEqual(a, c) {
		t.Error("two runs on the same seed differ")
	}
	if reflect.DeepEqual(a, seasonLines(t, b, seasonSeed+1)) {
		t.Error("a different seed gave the same season")
	}
}

func TestRunSeasonGolden(t *testing.T) {
	h := sha256.New()
	for _, line := range seasonLines(t, multiDateBundle(t), seasonSeed) {
		h.Write(line)
	}
	got := []byte(hex.EncodeToString(h.Sum(nil)) + "\n")
	path := filepath.Join("testdata", "season_golden.sha256")
	if *update {
		if err := os.WriteFile(path, got, 0o644); err != nil {
			t.Fatal(err)
		}
		return
	}
	want, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read golden: %v (run with -update to create it)", err)
	}
	if string(want) != string(got) {
		t.Errorf("season hash = %s, want %s", got, want)
	}
}
