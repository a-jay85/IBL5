package main

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// TestKeepLineCarriesACutToTheNextDay cuts one player's record, keeps it, and
// checks the line reaches the other list, survives the energy records file and
// goes back over the next day's .plr.
func TestKeepLineCarriesACutToTheNextDay(t *testing.T) {
	cut := []bundle.Player{
		{PID: 1, RealLifeFGM: 9},
		{PID: 7, RealLifeFGM: 465, RealLifeFGA: 960, RealLifeREB: 395, RealLifePF: 127, OO: 6, TD: 3},
	}
	other := []bundle.Player{{PID: 7, RealLifeFGM: 478, RealLifeFGA: 966, OO: 7, TD: 4}}
	pr := &practice{}
	pr.keepLine(7, cut, other)
	pr.keepLine(99, cut, other) // no such player: nothing kept

	if got, want := statLineOf(other[0]), statLineOf(cut[1]); got != want {
		t.Fatalf("other list = %+v, want %+v", got, want)
	}
	if len(pr.lines) != 1 {
		t.Fatalf("kept %d lines, want 1", len(pr.lines))
	}

	data, err := json.Marshal(pr.state())
	if err != nil {
		t.Fatal(err)
	}
	var left practiceState
	if err := json.Unmarshal(data, &left); err != nil {
		t.Fatal(err)
	}
	next := &practice{}
	next.restore(left)
	if next.lines[7] != pr.lines[7] {
		t.Fatalf("restored line = %+v, want %+v", next.lines[7], pr.lines[7])
	}

	plr := []backup.PlrPlayer{{PID: 1, RealLifeFGM: 9}, {PID: 7, RealLifeFGM: 478, RatingOO: 7, RatingTD: 4}}
	left.cutLines(plr)
	if plr[1].RealLifeFGM != 465 || plr[1].RealLifeFGA != 960 || plr[1].RealLifeREB != 395 ||
		plr[1].RealLifePF != 127 || plr[1].RatingOO != 6 || plr[1].RatingTD != 3 {
		t.Errorf("cut .plr line = %+v", plr[1])
	}
	if plr[0].RealLifeFGM != 9 {
		t.Errorf("uncut player changed: %+v", plr[0])
	}
}
