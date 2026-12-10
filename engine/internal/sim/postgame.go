package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// JSB's multiplier for each of the three post-game team amounts.
const (
	postGameLargeMult  = 102.0
	postGameSmallMult  = 100.0
	postGameMiddleMult = 102.0
)

// postGameTeamBases holds the three base numbers on one team's record that the
// post-game step reads. They are named by size: in the capture the small base
// is about a fifth of the large one and the middle base about two fifths.
type postGameTeamBases struct {
	Large, Small, Middle int
}

// postGameTeamAmounts holds the three amounts the step stores back.
type postGameTeamAmounts struct {
	Large, Small, Middle int
}

// postGameTeamAmount ports one of the three matching routines JSB runs on a
// team's record after a game (parity row pl-0042). It takes one raw draw,
// turns it into a factor in [0.8, 1.2), multiplies the base by the factor and
// then by mult, and truncates toward zero.
// Its draw comes from FUN_005c6100 and reads r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func postGameTeamAmount(base int, mult float64, r *rng.RNG) int {
	u := float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	// The conversions round each product before the next step, as JSB does. They
	// also stop the compiler from fusing a multiply and an add.
	factor := float64(u*0.4) + 0.8
	return int(float64(float64(base)*factor) * mult)
}

// rollPostGameTeamAmounts runs the three routines for one team in JSB's order:
// large, small, middle. Each takes one draw. This engine keeps no record that
// holds these amounts, so nothing calls it yet.
func rollPostGameTeamAmounts(b postGameTeamBases, r *rng.RNG) postGameTeamAmounts {
	var a postGameTeamAmounts
	a.Large = postGameTeamAmount(b.Large, postGameLargeMult, r)
	a.Small = postGameTeamAmount(b.Small, postGameSmallMult, r)
	a.Middle = postGameTeamAmount(b.Middle, postGameMiddleMult, r)
	return a
}
