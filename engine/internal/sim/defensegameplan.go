package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// Values of the defensive focus setting (dc_df). Any other value is no focus.
const (
	focusOutside = 1
	focusDrive   = 2
	focusPost    = 3
)

// Die sizes for the two intensity settings. The transition rating rolls the
// small die, so it moves more often than the other three.
const (
	intensityTransitionDie = 4
	intensityDie           = 8
)

// defenseGamePlan returns d with the four defense ratings moved by d's own game
// plan settings. JSB runs it once per trip, right after the outcome roll, on
// the defender in the ball handler's slot (parity row pl-0050). The net
// advantage reads the moved ratings. The shift lasts for that trip only, so
// the caller keeps the unmoved defender for everything else.
//
//   - Focus (dc_df) adds 1 to its own rating and a coin flip takes 1 from one
//     of the other two half-court ratings.
//   - Defensive intensity (dc_di) rolls once per rating, in the order
//     transition, drive, outside, post. A positive setting can take 1 off each
//     and a negative one can add 1. That is JSB's own sign.
//   - Offensive intensity (dc_oi) does the same when it is positive, in the
//     order transition, outside, post, drive, and can add 1 to each.
//
// A setting of 0 changes nothing and takes no draw. Most IBL players have all
// three at 0. The ones who do not carry theirs in the .plb depth chart. Capture
// pl-0050 pins the 0 case and a defensive intensity of 1.
func defenseGamePlan(d onCourt, r *rng.RNG) onCourt {
	switch d.DCDf {
	case focusOutside:
		d.OD++
		if focusCoin(r) {
			d.PD--
		} else {
			d.DD--
		}
	case focusDrive:
		d.DD++
		if focusCoin(r) {
			d.PD--
		} else {
			d.OD--
		}
	case focusPost:
		d.PD++
		if focusCoin(r) {
			d.OD--
		} else {
			d.DD--
		}
	}

	if d.DCDi != 0 {
		d.TD -= intensityShift(r, d.DCDi, intensityTransitionDie)
		d.DD -= intensityShift(r, d.DCDi, intensityDie)
		d.OD -= intensityShift(r, d.DCDi, intensityDie)
		d.PD -= intensityShift(r, d.DCDi, intensityDie)
	}
	if d.DCOi > 0 {
		d.TD += intensityShift(r, d.DCOi, intensityTransitionDie)
		d.OD += intensityShift(r, d.DCOi, intensityDie)
		d.PD += intensityShift(r, d.DCOi, intensityDie)
		d.DD += intensityShift(r, d.DCOi, intensityDie)
	}
	return d
}

// focusCoin is the focus setting's one draw, shared by the offense and defense
// game plans. It is true when the draw, scaled to [0, 1), lands strictly above
// one half. The draw comes from FUN_005c6100 and reads r.Raw(), so a replay
// logs api "raw" under the wrapper JSB names.
func focusCoin(r *rng.RNG) bool {
	return float64(r.Raw())*(1.0/(rng.RawMax+1)) > 0.5
}

// intensityShift rolls one die for an intensity setting and returns 1, 0 or
// -1, with the sign of the setting. Each step of the setting makes one more
// face of the die count.
func intensityShift(r *rng.RNG, setting, die int) int {
	roll := randInt(r, die)
	switch {
	case setting > 0 && roll <= setting:
		return 1
	case setting < 0 && roll > die+setting:
		return -1
	}
	return 0
}
