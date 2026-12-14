package backup

import "testing"

// threePointLine is a season line whose projected 3P‰ is exactly 387.5 in
// double arithmetic: Confidence 7 with conditioning 100 keeps 93 of 93 makes,
// and 93/240·1000 rounds to 387.5. It is a package variable so the compiler
// cannot fold the division at build time.
var threePointLine = seasonLine{
	Confidence: 7, Conditioning: 100,
	GP: 40, MIN: 1000,
	FGM: 200, FGA: 500,
	FTM: 50, FTA: 60,
	TGM: 93, TGA: 240,
}

// TestSeasonCompositesD80ExactHalfRoundsDown checks that a 3P‰ landing on an
// exact .5 rounds down. JSB rounds each step to a double, so 93/240·1000 is
// 387.5 and FUN_0049cd10 keeps 387: on rec-20261213-0731 day 9, PID 5654 has
// 93/240 at Confidence 7 and the pl-0032 tap reads +0xD80 = 387. On arm64 Go may
// fuse the ·1000 into roundPastHalf's subtraction, which skips that rounding
// and gives 388.
func TestSeasonCompositesD80ExactHalfRoundsDown(t *testing.T) {
	c := seasonCompositesFor(seasonComposites{}, threePointLine, compositeLeague{SeasonGames: 80})
	if c.D80 != 387 {
		t.Fatalf("D80 = %d, want 387", c.D80)
	}
}
