package sim

import "github.com/a-jay85/IBL5/engine/internal/bundle"

// staffRatings is the team's raw staff values, or all zero (no shift) when the
// bundle carries none.
func (t *teamState) staffRatings() bundle.TeamStaff {
	if t.team == nil || t.team.Staff == nil {
		return bundle.TeamStaff{}
	}
	return *t.team.Staff
}

// staffShift maps one raw staff value to the points it adds to a rating. It
// uses the coin the possession opening drew (local_f0, decompile 92945) and
// draws nothing. All-star games take no shift, as in transitionOpening.
func (gs *gameState) staffShift(value int) int {
	if isASG(gs.gameType) {
		return 0
	}
	return strategyAdjust(value, gs.openingCoin)
}

// staffOffense returns the ball handler with OO, DriveOff and PO moved by the
// staff values at +0x120, +0x124 and +0x128 (decompile 93078-93105). It runs
// right after the offense game plan, before the play-type pick.
//
// The first trip reads the offense's own record. JSB overwrites its team index
// with the defense at 93324-93330 and never sets it back, so every trip after
// an offensive rebound reads the DEFENSE's record. That is JSB's behavior
// (only writes in the loop: 0x4d90a4 and 0x4d90b9), so it is kept.
func (gs *gameState) staffOffense(h onCourt, trip int, offense, defense *teamState) onCourt {
	source := offense
	if trip > 0 {
		source = defense
	}
	staff := source.staffRatings()
	h.OO += gs.staffShift(staff.OO)
	h.DriveOff += gs.staffShift(staff.DriveOff)
	h.PO += gs.staffShift(staff.PO)
	return h
}

// staffDefense returns the guard with OD, DD, PD and TD moved by the defense's
// own staff values at +0x130 to +0x13c (decompile 93324-93368). It runs right
// after the defense game plan. Only the net advantage reads the result.
func (gs *gameState) staffDefense(d onCourt, defense *teamState) onCourt {
	staff := defense.staffRatings()
	d.OD += gs.staffShift(staff.OD)
	d.DD += gs.staffShift(staff.DD)
	d.PD += gs.staffShift(staff.PD)
	d.TD += gs.staffShift(staff.TD)
	return d
}
