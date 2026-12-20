package backup

import (
	"math"
	"testing"
)

// TestPlayerValuation pins PlayerValuation to the +0x540 doubles JSB held for
// players in capture pl-0007 (field d540), with their .plr lines as input.
func TestPlayerValuation(t *testing.T) {
	for i, c := range []struct {
		p    PlrPlayer
		want float64
	}{
		{PlrPlayer{Age: 28, Talent: 5, Skill: 4, Intangibles: 1, RatingOD: 7, RatingDD: 8, RatingPD: 1, RatingTD: 6, InjuryGames: 0, RealLifeGP: 71, RealLifeMIN: 1988, RealLifeFGM: 852, RealLifeFGA: 1671, RealLifeFTM: 358, RealLifeFTA: 411, RealLife3GM: 180, RealLifeORB: 85, RealLifeREB: 143, RealLifeAST: 647, RealLifeSTL: 124, RealLifeTVR: 230, RealLifeBLK: 3}, 19.34161854460094},
		{PlrPlayer{Age: 27, Talent: 3, Skill: 3, Intangibles: 3, RatingOD: 8, RatingDD: 9, RatingPD: 2, RatingTD: 8, InjuryGames: 0, RealLifeGP: 72, RealLifeMIN: 1800, RealLifeFGM: 474, RealLifeFGA: 1004, RealLifeFTM: 156, RealLifeFTA: 186, RealLife3GM: 140, RealLifeORB: 61, RealLifeREB: 219, RealLifeAST: 548, RealLifeSTL: 108, RealLifeTVR: 104, RealLifeBLK: 6}, 13.803788194444447},
		{PlrPlayer{Age: 22, Talent: 4, Skill: 4, Intangibles: 3, RatingOD: 7, RatingDD: 6, RatingPD: 9, RatingTD: 7, InjuryGames: 0, RealLifeGP: 71, RealLifeMIN: 1988, RealLifeFGM: 753, RealLifeFGA: 1446, RealLifeFTM: 367, RealLifeFTA: 417, RealLife3GM: 121, RealLifeORB: 187, RealLifeREB: 700, RealLifeAST: 316, RealLifeSTL: 110, RealLifeTVR: 100, RealLifeBLK: 111}, 25.756198679577466},
		{PlrPlayer{RealLifeMIN: 100, Age: 25}, 0},
		{PlrPlayer{RealLifeGP: 10, RealLifeMIN: 100, RealLifeFGM: 20, RealLifeFGA: 30, Age: 25, InjuryGames: 5}, 0},
	} {
		if got := PlayerValuation(c.p); math.Abs(got-c.want) > 1e-12 {
			t.Errorf("case %d: PlayerValuation = %v, want %v", i, got, c.want)
		}
	}

	// Every pinned double above is 28 or younger, so this relation is the only
	// check on the age factor past 28: each year takes 1% off.
	base := PlrPlayer{Age: 28, Talent: 5, Skill: 4, Intangibles: 1, RatingOD: 7, RatingDD: 8, RatingPD: 1, RatingTD: 6, RealLifeGP: 71, RealLifeMIN: 1988, RealLifeFGM: 852, RealLifeFGA: 1671, RealLifeFTM: 358, RealLifeFTA: 411, RealLife3GM: 180, RealLifeORB: 85, RealLifeREB: 143, RealLifeAST: 647, RealLifeSTL: 124, RealLifeTVR: 230, RealLifeBLK: 3}
	old := base
	old.Age = 35
	if got, want := PlayerValuation(old), PlayerValuation(base)*0.93; math.Abs(got-want) > 1e-12 {
		t.Errorf("age 35 valuation = %v, want 0.93 of the age 28 value, %v", got, want)
	}
}
