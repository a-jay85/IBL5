package main

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

// TestCutLinesCarryToTheNextDay takes one cut line through the energy records
// state's JSON and checks it goes back over the next day's .plr. The Season
// side (keeping the line) is sim.TestSeasonKeepsCutLines.
func TestCutLinesCarryToTheNextDay(t *testing.T) {
	cut := bundle.Player{PID: 7, RealLifeFGM: 465, RealLifeFGA: 960, RealLifeREB: 395, RealLifePF: 127, OO: 6, TD: 3}
	st := practiceState{Lines: map[int]sim.StatLine{7: sim.StatLineOf(cut)}}
	data, err := json.Marshal(st)
	if err != nil {
		t.Fatal(err)
	}
	var left practiceState
	if err := json.Unmarshal(data, &left); err != nil {
		t.Fatal(err)
	}
	if left.Lines[7] != st.Lines[7] {
		t.Fatalf("carried line = %+v, want %+v", left.Lines[7], st.Lines[7])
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
