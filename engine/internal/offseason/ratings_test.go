package offseason

import "testing"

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
