package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// offenseGamePlan ports FUN_004e4a30. It returns h with the ball handler's
// four offense ratings moved by h's own offense settings, for one trip only.
// The focus (dc_of) adds 1 to its own rating, and a coin flip takes 1 from one
// of the other two half-court ratings. A negative offense intensity (dc_oi)
// rolls once per rating and can take 1 off each. The transition rating rolls
// first, on the small die. A focus outside 1 to 3 with an intensity of 0 or
// more takes no draw.
func offenseGamePlan(h onCourt, r *rng.RNG) onCourt {
	outside, drive, post, transition := &h.OO, &h.DriveOff, &h.PO, &h.TransOff
	switch h.DCOf {
	case focusOutside:
		*outside++
		if focusCoin(r) {
			*post--
		} else {
			*drive--
		}
	case focusDrive:
		*drive++
		if focusCoin(r) {
			*post--
		} else {
			*outside--
		}
	case focusPost:
		*post++
		if focusCoin(r) {
			*outside--
		} else {
			*drive--
		}
	}

	if h.DCOi < 0 {
		*transition += intensityShift(r, h.DCOi, intensityTransitionDie)
		*drive += intensityShift(r, h.DCOi, intensityDie)
		*outside += intensityShift(r, h.DCOi, intensityDie)
		*post += intensityShift(r, h.DCOi, intensityDie)
	}
	return h
}
