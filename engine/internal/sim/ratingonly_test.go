package sim

import (
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// websiteBundle is the fixture as the website would send it: ratings only,
// with stamina on the database's minutes-per-game scale.
func websiteBundle(t *testing.T) bundle.Bundle {
	t.Helper()
	b := loadPathShareBundle(t, "bundle.json")
	if !isRatingOnly(b) {
		t.Fatal("bundle.json must stay rating-only")
	}
	for i := range b.Players {
		b.Players[i].Stamina = 30
		b.Players[i].AST = 40
	}
	return b
}

// TestRatingOnlyBundle_BlocksInjuriesFreeThrows guards the website path. A
// rating-only bundle must still block shots, hurt players, and shoot free
// throws near the ratings.
func TestRatingOnlyBundle_BlocksInjuriesFreeThrows(t *testing.T) {
	const games = 400
	b := websiteBundle(t)
	var blk, ast, inj, ftm, fta int
	for g := uint64(0); g < games; g++ {
		for _, gr := range Simulate(b, foulRateSeed+g).Games {
			for _, p := range gr.PlayerBoxes {
				blk += p.GameBLK
				ast += p.GameAST
				ftm += p.GameFTM
				fta += p.GameFTA
			}
			inj += len(gr.Injuries)
			for _, e := range gr.Events {
				if e.Clock < 0 {
					t.Fatalf("seed %d: %s event in period %d at clock %d", foulRateSeed+g, e.Kind, e.Period, e.Clock)
				}
			}
		}
	}
	blkPer, injPer := float64(blk)/games, float64(inj)/games
	ft := float64(ftm) / float64(fta)
	if a := float64(ast) / games; a < 20 || a > 80 {
		t.Errorf("assists per game = %.2f, want 20 to 80", a)
	}
	t.Logf("blk/game %.2f inj/game %.3f ft %.3f (%d FTA)", blkPer, injPer, ft, fta)
	if blkPer < 5 || blkPer > 20 {
		t.Errorf("blocks per game = %.2f, want 5 to 20", blkPer)
	}
	if injPer < 0.05 || injPer > 0.5 {
		t.Errorf("injuries per game = %.3f, want 0.05 to 0.5", injPer)
	}
	if ft < 0.65 || ft > 0.85 {
		t.Errorf("free-throw share = %.3f, want 0.65 to 0.85", ft)
	}
}

func TestWithRatingStandIns(t *testing.T) {
	in := bundle.Bundle{Players: []bundle.Player{
		{PID: 1, Foul: 90, AST: 60, DCSFDepth: 1, BLK: 50, Stamina: 30, DCMinutes: 30, Skill: 3, Talent: 3},
		{PID: 2, Pos: "C", BLK: 0, Stamina: 2},
	}}
	before := append([]bundle.Player(nil), in.Players...)
	out := withRatingStandIns(in)

	if !reflect.DeepEqual(in.Players, before) {
		t.Error("the caller's players changed")
	}
	if out.LeagueBlk48 != ratingOnlyLeagueBlk48 {
		t.Errorf("LeagueBlk48 = %v, want %v", out.LeagueBlk48, ratingOnlyLeagueBlk48)
	}
	if got := out.Players[0]; got.DE8 != 50*blkRatingPer48 || got.Stamina != 636 {
		t.Errorf("player 1 DE8 %v Stamina %d, want %v and 636", got.DE8, got.Stamina, 50*blkRatingPer48)
	}
	if got := out.Players[1]; got.DE8 != 0 || got.Stamina != 480 {
		t.Errorf("player 2 DE8 %v Stamina %d, want 0 and the 480 floor", got.DE8, got.Stamina)
	}
	if a, b := out.Players[0].DCMinutes, out.Players[1].DCMinutes; a != 30 || b != 2 {
		t.Errorf("DCMinutes = %d and %d, want the target 30 and the stamina 2", a, b)
	}
	if got := out.LeagueAST48ByPos; got[3] != out.Players[0].DefAST48 || got[5] != out.Players[1].DefAST48 || got[1] != 0 {
		t.Errorf("LeagueAST48ByPos = %v, want each slot's own player", got)
	}
	if a, b := out.Players[0].DF0, out.Players[1].DF0; a >= b || a <= 0 {
		t.Errorf("DF0 = %v and %v, want the higher foul rating lower", a, b)
	}
	if a, b := out.Players[0].DefAST48, out.Players[1].DefAST48; a <= b || b <= 0 {
		t.Errorf("DefAST48 = %v and %v, want the higher AST rating higher", a, b)
	}
	if a, b := out.Players[0].Pos, out.Players[1].Pos; a != "SF" || b != "C" {
		t.Errorf("Pos = %q and %q, want the depth slot SF and the given C", a, b)
	}
	for _, p := range out.Players {
		if p.DF8 < 2 || p.DF8 > 5 {
			t.Errorf("pid %d DF8 = %d, want 2 to 5", p.PID, p.DF8)
		}
	}
}

// TestWithRatingStandIns_FileBuilt: a bundle with either league table came
// from JSB's own files, so every input stays as built.
func TestWithRatingStandIns_FileBuilt(t *testing.T) {
	for name, b := range map[string]bundle.Bundle{
		"blk48":  {LeagueBlk48: 1.7},
		"rate48": {LeagueRate48: &bundle.LeagueRate48{}},
	} {
		b.Players = []bundle.Player{{PID: 1, BLK: 50, Stamina: 30}}
		if out := withRatingStandIns(b); !reflect.DeepEqual(out, b) {
			t.Errorf("%s: bundle changed", name)
		}
	}
}
