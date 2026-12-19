package sim

import (
	"reflect"
	"slices"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// websiteSeasonBundle is multiDateBundle with only the fields the website sends
// (ibl5/classes/EngineBundle/Dto/Player.php): no record number, no injury
// rating and no real-life line.
func websiteSeasonBundle(t *testing.T) bundle.Bundle {
	t.Helper()
	b := multiDateBundle(t)
	for i := range b.Players {
		p := &b.Players[i]
		p.Ordinal, p.DF8, p.RealLifeGP, p.RealLifeMIN = 0, 0, 0, 0
		p.Stamina = 30
	}
	if !isRatingOnly(b) {
		t.Fatal("the website's bundle must be rating-only")
	}
	return b
}

// The injury rating a rating-only bundle gets must still be there after every
// game, or the practice roll can hurt nobody.
func TestRunSeasonKeepsInjuryRatingOnWebsiteBundle(t *testing.T) {
	b := websiteSeasonBundle(t)
	for k, s := range playSeasonSteps(t, b, seasonSeed) {
		for _, p := range b.Players {
			if s.state.Ratings[p.PID] <= 0 {
				t.Fatalf("after game %d player %d has injury rating %d, want above 0", k+1, p.PID, s.state.Ratings[p.PID])
			}
		}
	}
}

// websiteCutSeed is a seed whose season on websiteSeasonBundle has an in-game
// injury that takes a point off a play rating before the last game.
const websiteCutSeed = 315

// The cut must reach both lists: the players the next game is played from, which
// is where Season.PlayGame reads the line it keeps, and the Season's own.
func TestRunSeasonKeepsInGameCutOnWebsiteBundle(t *testing.T) {
	if !websiteCutSurvives(t, websiteCutSeed) {
		t.Errorf("seed %d: no in-game injury left a cut play rating for the next game", websiteCutSeed)
	}
}

func websiteCutSurvives(t *testing.T, seed uint64) bool {
	t.Helper()
	b := websiteSeasonBundle(t)
	whole := map[int]StatLine{}
	for _, p := range b.Players {
		whole[p.PID] = StatLineOf(p)
	}
	cut := map[int]StatLine{}
	survived := false
	err := runSeason(b, rng.New(seed), func(s *Season, gr result.GameResult) error {
		for pid, line := range cut {
			survived = true
			for _, p := range s.players {
				if p.PID == pid && StatLineOf(p) != line {
					t.Errorf("player %d line after the next game = %+v, want the cut line %+v", pid, StatLineOf(p), line)
				}
			}
		}
		clear(cut)
		for _, in := range gr.Injuries {
			if line := s.State().Lines[in.PID]; line != whole[in.PID] {
				cut[in.PID] = line
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	return survived
}

// practiceHurtSeeds is how many seasons the practice-injury test may play. A
// website player has a rating of 2 to 5 on a die of 11667, so most seasons of
// this length have no practice injury.
const practiceHurtSeeds = 60

func TestRunSeasonRollsPracticeInjuriesOnWebsiteBundle(t *testing.T) {
	b := websiteSeasonBundle(t)
	for seed := range uint64(practiceHurtSeeds) {
		before := map[int]int{}
		for k, s := range playSeasonSteps(t, b, seed) {
			if b.Schedule[k].GameType == bundle.GameTypePlayoff {
				break // a playoff opener has its own roll
			}
			inGame := map[int]bool{}
			for _, in := range s.gr.Injuries {
				inGame[in.PID] = true
			}
			for pid, games := range s.state.Games {
				if games != before[pid] && !inGame[pid] {
					return
				}
			}
			before = s.state.Games
		}
	}
	t.Errorf("no player was hurt between games in %d seasons", practiceHurtSeeds)
}

func TestRunSeasonTradePassSeesWebsitePlayers(t *testing.T) {
	b := websiteSeasonBundle(t)
	games := 0
	err := runSeason(b, rng.New(seasonSeed), func(s *Season, gr result.GameResult) error {
		games++
		lists := tradeLists(s.players, s.healed)
		for _, team := range []int{gr.VisitorTeamID, gr.HomeTeamID} {
			if n := len(lists[team]); n < tradeMinList {
				t.Fatalf("game %d: team %d has %d players on its trade list, want at least %d", games, team, n, tradeMinList)
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

// A bundle that carries real-life minutes still leaves out a player with none.
func TestTradeListsMinutesRule(t *testing.T) {
	players := []bundle.Player{
		{PID: 1, TeamID: 1, Ordinal: 1, Name: "A", DCCanPlayInGame: 1, RealLifeMIN: 900},
		{PID: 2, TeamID: 1, Ordinal: 2, Name: "B", DCCanPlayInGame: 1},
	}
	if n := len(tradeLists(players, 0)[1]); n != 1 {
		t.Errorf("with one player's minutes known: %d on the list, want 1", n)
	}
	players[0].RealLifeMIN = 0
	if n := len(tradeLists(players, 0)[1]); n != 2 {
		t.Errorf("with nobody's minutes known: %d on the list, want 2", n)
	}
}

func TestWithStandInOrdinals(t *testing.T) {
	in := []bundle.Player{{PID: 1, TeamID: 2}, {PID: 2, TeamID: 0}, {PID: 3, TeamID: 1}, {PID: 4, TeamID: 2}}
	for n := range teamSlots {
		in = append(in, bundle.Player{PID: 100 + n, TeamID: 1})
	}
	before := slices.Clone(in)
	out := withStandInOrdinals(in)
	if !reflect.DeepEqual(in, before) {
		t.Error("the caller's players changed")
	}
	for i, want := range []int{31, 0, 1, 32} {
		if out[i].Ordinal != want {
			t.Errorf("player %d ordinal = %d, want %d", out[i].PID, out[i].Ordinal, want)
		}
	}
	// Team 1 has 31 players: 1 to 30 fill its block, and the last keeps 0.
	if a, z := out[len(out)-2].Ordinal, out[len(out)-1].Ordinal; a != teamSlots || z != 0 {
		t.Errorf("team 1's last two ordinals = %d and %d, want %d and 0", a, z, teamSlots)
	}
	if again := withStandInOrdinals(out); !reflect.DeepEqual(again, out) {
		t.Error("a second fill changed the players")
	}

	in[3].Ordinal = 7
	if out := withStandInOrdinals(in); !reflect.DeepEqual(out, in) {
		t.Error("a bundle that carries a record number was filled")
	}
}

// SimulateWith fills the stand-ins again on every game of a season, so a second
// fill must change nothing.
func TestWithSeasonStandInsTwice(t *testing.T) {
	once := withSeasonStandIns(websiteSeasonBundle(t))
	if twice := withSeasonStandIns(once); !reflect.DeepEqual(twice, once) {
		t.Error("a second fill changed the bundle")
	}
	if isRatingOnly(once) {
		t.Error("a filled bundle still counts as rating-only, so its stamina would be scaled again")
	}
}

func TestRunSeasonStopsWhenTeamIsShort(t *testing.T) {
	b := websiteSeasonBundle(t)
	team, left := b.Schedule[0].HomeTeamID, minGamePlayers-1
	for i := range b.Players {
		if b.Players[i].TeamID != team {
			continue
		}
		if left == 0 || b.Players[i].DCCanPlayInGame == 0 {
			b.Players[i].DCCanPlayInGame = 0
			continue
		}
		left--
	}
	emitted := 0
	err := RunSeason(b, seasonSeed, func(result.GameResult) error { emitted++; return nil })
	if err == nil {
		t.Fatal("RunSeason played a team with four able players")
	}
	for _, want := range []string{"game 0", b.Schedule[0].Date, "team 3 has 4 players"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("error %q does not name %q", err, want)
		}
	}
	if emitted != 0 {
		t.Errorf("%d games emitted, want 0", emitted)
	}
}
