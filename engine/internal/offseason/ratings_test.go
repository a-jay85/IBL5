package offseason

import (
	"path/filepath"
	"testing"
)

// ratings reads the 12 ratings at byte 555.
func (rec record) ratings() [12]int {
	var out [12]int
	for i := range out {
		out[i] = rec.num(offRatings+i*widthRating, widthRating)
	}
	return out
}

func TestCalcRatingsFixedVectors(t *testing.T) {
	// Real players from the 06-07_34 save. Both average under 24 minutes a
	// game, so the minutes factor moves their volume ratings.
	for _, c := range []struct {
		slot  int
		stats [statCount]int
		want  [12]int
	}{
		{4, [statCount]int{74, 1628, 443, 965, 136, 168, 115, 282, 51, 157, 230, 41, 86, 15, 122},
			[12]int{65, 48, 34, 81, 63, 41, 10, 19, 39, 20, 79, 4}},
		{43, [statCount]int{76, 1596, 250, 494, 48, 66, 0, 4, 159, 388, 28, 40, 177, 216, 167},
			[12]int{47, 51, 13, 73, 0, 0, 33, 42, 4, 20, 56, 67}},
	} {
		rec := buildRoster(t, player{slot: c.slot, name: "A", stats: c.stats}).at(c.slot)
		calcRatings(rec)
		if got := rec.ratings(); got != c.want {
			t.Errorf("slot %d ratings = %v, want %v", c.slot, got, c.want)
		}
	}
}

func TestCalcRatingsLeavesZeroGames(t *testing.T) {
	noGames, noMinutes := starter(1, 1, 25, 28), starter(1, 1, 25, 28)
	noGames.stats[colGP], noMinutes.stats[colMIN] = 0, 0
	for name, p := range map[string]player{"no games": noGames, "no minutes": noMinutes} {
		rec := buildRoster(t, p).at(1)
		before := rec.ratings()
		calcRatings(rec)
		if got := rec.ratings(); got != before {
			t.Errorf("%s: ratings went from %v to %v", name, before, got)
		}
	}
}

// TestCalcRatingsZeroGamesMatchesJSB shows why calcRatings may skip a line with no
// games or no minutes. FUN_0043bc50 has no such exit: it reads 0 minutes as 1 and
// gives 0 games the top minutes factor. No save on hand sends it such a player, so
// there is no JSB answer to check that math against. A save that does fails here.
func TestCalcRatingsZeroGamesMatchesJSB(t *testing.T) {
	replayData := filepath.Join("..", "..", "cmd", "jsbreplay", "testdata")
	for name, plr := range map[string][]byte{
		"probe End Season":    readSaveFixture(t, "endseason-probe.pre.plr"),
		"recorded End Season": readGzip(t, filepath.Join(replayData, "offseason-end-season.pre.plr.gz")),
		"recorded Camp":       readGzip(t, filepath.Join(replayData, "offseason-camp.pre.plr.gz")),
	} {
		ro, players := mustParse(t, plr), 0
		for slot := 1; slot <= lastPlayerSlot; slot++ {
			rec := ro.at(slot)
			if !rec.named() {
				continue
			}
			players++
			if s := rec.stats(); s[colGP] == 0 || s[colMIN] == 0 {
				t.Errorf("%s: slot %d has %d games and %d minutes, so check it against FUN_0043bc50", name, slot, s[colGP], s[colMIN])
			}
		}
		if players < 500 {
			t.Errorf("%s: only %d named players", name, players)
		}
	}
}

func TestCalcRatingsClampsHundredTo99(t *testing.T) {
	// 480 minutes at 48 a game keeps the factor at 1, so assists of 170 over
	// 480 minutes give 100 * 170 / 170 = 100.
	for assists, want := range map[int]int{168: 98, 170: 99, 340: 99, 342: 201} {
		p := player{slot: 1, name: "A"}
		p.stats[colGP], p.stats[colMIN], p.stats[colAST] = 10, 480, assists
		rec := buildRoster(t, p).at(1)
		calcRatings(rec)
		if got := rec.ratings()[8]; got != want {
			t.Errorf("%d assists rate %d, want %d", assists, got, want)
		}
	}
}

func TestPctRounding(t *testing.T) {
	for _, c := range []struct{ made, att, want int }{
		{0, 0, 0}, {0, 9, 0}, {9, 9, 100},
		{1, 3, 33}, {2, 3, 67},
		{7, 8, 87}, {5, 8, 62}, {1, 8, 12}, // an exact half stays down
		{11, 40, 28}, {22, 80, 28}, // a half that the division leaves just above
		{1, 40, 2}, // a half that joining the steps would round up
	} {
		if got := pct(c.made, c.att); got != c.want {
			t.Errorf("pct(%d, %d) = %d, want %d", c.made, c.att, got, c.want)
		}
	}
}

// An empty record gets a turnover rating of 99 and zeros. Slot 1321 is the first
// empty record JSB does not save.
func TestRateOldLines(t *testing.T) {
	old := [12]int{50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61}
	played := starter(1, 10, 25, 28)
	ro := buildRoster(t, played, player{slot: 2}, player{slot: 1320}, player{slot: 1321}, starter(1441, 0, 25, 28))
	for slot := 1; slot <= maxSlot; slot++ {
		if rec := ro.at(slot); rec != nil {
			for i, v := range old {
				put(t, rec, offRatings+i*widthRating, widthRating, v)
			}
		}
	}
	if err := rateOldLines(ro); err != nil {
		t.Fatal(err)
	}
	empty := [12]int{turnoverRating: 99}
	rated := buildRoster(t, played).at(1)
	calcRatings(rated)
	for slot, want := range map[int][12]int{1: rated.ratings(), 2: empty, 1320: empty, 1321: old, 1441: old} {
		if got := ro.at(slot).ratings(); got != want {
			t.Errorf("slot %d ratings = %v, want %v", slot, got, want)
		}
	}
}
