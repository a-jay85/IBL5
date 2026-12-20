package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func settingsPlayer() bundle.Player {
	return bundle.Player{
		PID: 7, TeamID: 1, Ordinal: 1, DCCanPlayInGame: 1, Composites: true,
		RealLifeMIN: 1000, RealLifeFGA: 500, RealLife3GA: 100,
		DB8: 2, DC0: 6, D78: 3, D90: 18, DE0: 4, DefAST48: 5, DD0: 1.5, DE8: 0.5, DF0: 3, Stamina: 1000,
	}
}

var neutralDraw = SettingsDraw{OffBoard: 1, DefBoard: 1}

func TestGameSettingsAllZeroKeepsEveryRate(t *testing.T) {
	p := settingsPlayer()
	draw := neutralDraw
	draw.Ball = 4.25
	got := applyGameSettings(p, draw)
	if want := per48Min(p.RealLife3GA, p.RealLifeMIN); got.DB0 != want {
		t.Errorf("DB0 = %v, want the season rate %v", got.DB0, want)
	}
	got.DB0 = 0
	if got != p {
		t.Errorf("player changed:\n got %+v\nwant %+v", got, p)
	}
}

// The expected numbers are worked by hand from the assembly of FUN_004e4e90.
func TestGameSettingsMoveTheRatesJSBMoves(t *testing.T) {
	type rates struct{ DB0, D90, D78, DE0, AST, DD0, DE8, DF0, DB8, DC0, Stamina float64 }
	cases := []struct {
		name       string
		oi, di, bh int
		draw       SettingsDraw
		want       rates
	}{
		{"ball handling", 0, 0, 2, SettingsDraw{Ball: 1.5, OffBoard: 1, DefBoard: 1},
			rates{4.656, 17.46, 2.91, 4.12, 5.15, 1.5, 0.5, 3, 2, 6, 900}},
		{"offense up", 2, 0, 0, neutralDraw, rates{5.28, 19.8, 3.3, 4.4, 4.5, 1.5, 0.5, 3, 2, 6, 900}},
		{"offense down", -2, 0, 0, neutralDraw, rates{4.32, 16.2, 2.7, 3.6, 4.5, 1.5, 0.5, 3, 2, 6, 1100}},
		{"defense up", 0, 1, 0, neutralDraw, rates{4.8, 18, 3, 4, 5, 1.575, 0.525, 3.15, 2, 6, 950}},
		{"rebound focus", 0, 0, 0, SettingsDraw{OffBoard: 0.95, DefBoard: 1.05},
			rates{4.8, 18, 3, 4, 5, 1.5, 0.5, 3, 1.9, 6.3, 1000}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			p := settingsPlayer()
			p.DCOi, p.DCDi, p.DCBh = c.oi, c.di, c.bh
			g := applyGameSettings(p, c.draw)
			for _, v := range []struct {
				name      string
				got, want float64
				tolerance float64
			}{
				{"DB0", threePtBucketWeight(onCourt{Player: g}), c.want.DB0, 1e-9}, {"D90", g.D90, c.want.D90, 1e-9},
				{"D78", g.D78, c.want.D78, 1e-9}, {"DE0", g.DE0, c.want.DE0, 1e-9},
				{"DefAST48", g.DefAST48, c.want.AST, 1e-9}, {"DD0", g.DD0, c.want.DD0, 1e-9},
				{"DE8", g.DE8, c.want.DE8, 1e-9}, {"DF0", g.DF0, c.want.DF0, 1e-9},
				{"DB8", g.DB8, c.want.DB8, 1e-9}, {"DC0", g.DC0, c.want.DC0, 1e-9},
				// The energy is truncated, so a product just under a whole number loses one.
				{"Stamina", float64(g.Stamina), c.want.Stamina, 1},
			} {
				if math.Abs(v.got-v.want) > v.tolerance {
					t.Errorf("%s = %v, want %v", v.name, v.got, v.want)
				}
			}
		})
	}
}

// A rebound focus takes its extra draw right after the player's own, and the
// home roster starts at slot 30.
func TestGameStartPassDrawOrder(t *testing.T) {
	away, home := settingsPlayer(), settingsPlayer()
	away.DCOf, away.DCDf = 1, 3
	home.PID, home.TeamID, home.Ordinal = 8, 2, 31
	values := make([]int, GameStartPassDraws+2)
	values[0], values[1], values[2], values[32] = 16384, 16384, 8192, 24576
	r, err := rng.NewReplay(values)
	if err != nil {
		t.Fatal(err)
	}
	g := bundle.Game{VisitorTeamID: 1, HomeTeamID: 2}
	got, err := GameStartPass([]bundle.Player{away, home}, g, map[int]int{7: 4, 8: 2}, r)
	if err != nil {
		t.Fatal(err)
	}
	if len(r.Draws()) != len(values) {
		t.Errorf("took %d draws, want %d", len(r.Draws()), len(values))
	}
	if want := (SettingsDraw{Ball: 2, OffBoard: 0.95, DefBoard: 1.025}); got[7] != want {
		t.Errorf("visitor draw = %+v, want %+v", got[7], want)
	}
	if want := (SettingsDraw{Ball: 1.5, OffBoard: 1, DefBoard: 1}); got[8] != want {
		t.Errorf("home draw = %+v, want %+v", got[8], want)
	}
}

func TestWithGameSettingsLeavesTheSeasonRecords(t *testing.T) {
	players := []bundle.Player{settingsPlayer()}
	players[0].DCBh = 2
	before := players[0]
	out := withGameSettings(players, map[int]SettingsDraw{7: {Ball: 2, OffBoard: 1, DefBoard: 1}})
	if players[0] != before {
		t.Error("the caller's player changed")
	}
	if out[0].D90 >= before.D90 {
		t.Errorf("D90 = %v, want below %v", out[0].D90, before.D90)
	}
}

// The block step reads a defender's season three-point rate (+0xDA8), which the
// settings pass leaves alone. Only +0xDB0 moves.
func TestGameSettingsLeaveTheBlockStepsThreeRate(t *testing.T) {
	p := settingsPlayer()
	p.DCBh = 2
	g := onCourt{Player: applyGameSettings(p, SettingsDraw{Ball: 1.5, OffBoard: 1, DefBoard: 1})}
	if threePtBucketWeight(g) >= 4.8 {
		t.Fatalf("DB0 = %v, want the settings to lower it below 4.8", threePtBucketWeight(g))
	}
	if got := blockSlotInputs([]onCourt{g})[0].da8; math.Abs(got-4.8) > 1e-9 {
		t.Errorf("block step da8 = %v, want the season rate 4.8", got)
	}
}

// JSB stores the live energy before the settings pass cuts +0xDFC, so a player
// tips off with the uncut energy and comes back at halftime with the cut one.
func TestSettingsCutTheCeilingButNotTheTipOffEnergy(t *testing.T) {
	season := []bundle.Player{settingsPlayer()}
	season[0].Stamina, season[0].DCOi, season[0].DCDi = 480, 1, 2
	season[0].DCPGDepth = 1
	players := withGameSettings(season, map[int]SettingsDraw{7: neutralDraw})
	if players[0].Stamina != 410 {
		t.Fatalf("ceiling = %d, want 410", players[0].Stamina)
	}
	records := &EnergyRecords{}
	tm := newTeamState(players, 1, false)
	tm.seedTipOffEnergy(season)
	tm.startGame(records)
	if tm.energy[7] != 480 || records.energy[1] != 480 || tm.players[0].energy != 480 {
		t.Errorf("tip-off energy = %v, record %v, on court %v, want 480",
			tm.energy[7], records.energy[1], tm.players[0].energy)
	}
	tm.restoreFull()
	if tm.energy[7] != 410 {
		t.Errorf("halftime energy = %v, want 410", tm.energy[7])
	}
}
