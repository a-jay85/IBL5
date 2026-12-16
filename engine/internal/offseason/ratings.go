package offseason

import "math"

// engDivisors are the league averages JSB divides a player's volume by.
type engDivisors struct{ twoGA, fta, threeGA, orb, drb, ast, stl, to, blk int }

// ibl5Eng holds IBL's own values, from the IBL5.eng file every league save
// carries. Files does not hold that file, so they are pinned here.
// TestArchiveEngMatchesLeagueEng checks them against a real save.
var ibl5Eng = engDivisors{twoGA: 301, fta: 142, threeGA: 128, orb: 137, drb: 157, ast: 170, stl: 58, to: 116, blk: 93}

// calcRatings ports Calculate Ratings, FUN_0043bc50: the 12 ratings at byte 555
// from the stat line at byte 52. A line with no games or no minutes keeps the
// ratings it has.
func calcRatings(rec record) {
	s := rec.stats()
	g, min := s[colGP], s[colMIN]
	if g == 0 || min == 0 {
		return
	}
	f := math.Min(1, 1+(float64(min)/float64(g)-24)/96)
	vol := func(count, avg int) int {
		return ftol(100 * (float64(count) / float64(min) * 480 * f) / float64(avg))
	}
	twoGA, twoGM := s[colFGA]-s[col3GA], s[colFGM]-s[col3GM]
	for i, v := range []int{
		vol(twoGA, ibl5Eng.twoGA), pct(twoGM, twoGA),
		vol(s[colFTA], ibl5Eng.fta), pct(s[colFTM], s[colFTA]),
		vol(s[col3GA], ibl5Eng.threeGA), pct(s[col3GM], s[col3GA]),
		vol(s[colORB], ibl5Eng.orb), vol(s[colREB]-s[colORB], ibl5Eng.drb),
		vol(s[colAST], ibl5Eng.ast), vol(s[colSTL], ibl5Eng.stl),
		100 - vol(s[colTO], ibl5Eng.to), vol(s[colBLK], ibl5Eng.blk),
	} {
		if v >= 100 && v <= 200 {
			v = 99
		}
		// set leaves a value over three digits out, so the old rating stays.
		_ = rec.set(offRatings+i*widthRating, widthRating, v)
	}
}

// pct is made out of att in whole percent, with a half rounded up.
func pct(made, att int) int {
	if att == 0 {
		return 0
	}
	return int(math.Floor(100*float64(made)/float64(att) + 0.5))
}
