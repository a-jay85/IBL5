package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// playCallShotRoll ports the shot-target roll at 0x4d8b0f in FUN_004d8570
// (decompile 93104-93120). called is local_15d. Play types 5 and 6 skip the
// roll with no draw. Play types 1, 2 and 3 set the threshold to twice w1, w2 or
// w3; any other type keeps it at 0. The draw is rand_int over w1+w2+w3, and
// over is true when the draw lands above the threshold.
func playCallShotRoll(called bool, playType, w1, w2, w3 int, r *rng.RNG) (rolled, over bool) {
	if !called {
		return false, false
	}
	if playType == 5 || playType == 6 {
		return false, false
	}
	threshold := 0
	switch playType {
	case 1:
		threshold = 2 * w1
	case 2:
		threshold = 2 * w2
	case 3:
		threshold = 2 * w3
	}
	return true, threshold < randIntFromRaw(r.Raw(), w1+w2+w3)
}

// playCall is the play a possession's handler pick leaves behind. It lasts for
// the whole possession, offensive rebounds included. A simulated game always
// starts it at ballHandlerPlayPossession with prior and called false.
type playCall struct {
	// playType is JSB's play code: 1 outside, 2 drive, 3 post. 5 and 6 come
	// only from a caller that sets them.
	playType int
	// prior is true when the handler pick was given a prior handler.
	prior bool
	// called is true while the handler still holds to the called play type.
	called bool
}

// pickShotType picks one trip's play type (decompile 93104-93250). handler
// carries the unmoved ratings and moved the ones offenseGamePlan returned.
//
// A called play type rolls playCallShotRoll on the unmoved ratings. A roll over
// the threshold ends the call, and the play type is then picked with one draw.
// A call that holds keeps its play type and draws nothing more, except on a
// putback or play type 6, where the one pick draw still runs.
//
// With nothing called, a first pick takes the two draws of selectShotType. A
// prior handler, or play type 5 or 6, drops the first of the two.
func (c *playCall) pickShotType(putback bool, handler, moved, defender onCourt, r *rng.RNG) playType {
	if c.called {
		if _, over := playCallShotRoll(c.called, c.playType, handler.OO, handler.DriveOff, handler.PO, r); over {
			c.called = false
		} else if !putback && c.playType != 6 {
			return playType(c.playType - 1)
		}
		return c.pickOnce(moved, defender, r)
	}
	if c.prior || c.playType == 5 || c.playType == 6 {
		return c.pickOnce(moved, defender, r)
	}
	pt := selectShotType(moved, defender, r)
	c.playType = int(pt) + 1
	return pt
}

// pickOnce takes the pick draw alone and records the play type it lands on.
func (c *playCall) pickOnce(moved, defender onCourt, r *rng.RNG) playType {
	w1, w2, w3 := shotPickWeights(moved, defender)
	pt := shotTypePick(w1, w2, w3, r)
	c.playType = int(pt) + 1
	return pt
}
