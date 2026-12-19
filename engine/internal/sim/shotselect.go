package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// shotTypeWeights is the per-slot matchup tax/bonus table (00_MASTER_REFERENCE
// "Shot Type Selection"), indexed [slot-1] → {OO_wt, DO_wt, PO_wt}. The offense
// subtracts the weight of its own roster position (shotTypeOffenseSlot) and
// adds the weight of the defender's lineup slot per
// category, so an aligned matchup cancels and a mismatch skews attempts toward
// the defender's weak play type. These control which play type is *attempted*,
// not how good its net advantage is.
var shotTypeWeights = [5][3]int{
	slotPG - 1: {9, 9, 1},
	slotSG - 1: {8, 8, 3},
	slotSF - 1: {7, 7, 5},
	slotPF - 1: {5, 5, 7},
	slotC - 1:  {4, 4, 8},
}

// shotTypeOffenseSlot is the weight row the handler reads: JSB matches his
// roster position text against SG, SF, PF and C and falls back to PG, so a
// guard playing out of position keeps his guard weights. A player with no
// position text (a hand-built fixture) reads his lineup slot.
func shotTypeOffenseSlot(handler onCourt) int {
	switch handler.Pos {
	case "":
		return handler.slot
	case "SG":
		return slotSG
	case "SF":
		return slotSF
	case "PF":
		return slotPF
	case "C":
		return slotC
	default:
		return slotPG
	}
}

// adjustedShotWeights returns the floored adjusted OO/DO/PO weights for a
// handler defended by the given defender. Each adjusted rating is floored at 1
// so every play type keeps a positive selection probability (no NaN/zero-sum).
// The rating itself has no floor, as in JSB: the handler's game plan can move a
// rating of 1 down to -1, and the slot weights are applied to that value.
func adjustedShotWeights(handler, defender onCourt) (oo, do, po float64) {
	off := shotTypeWeights[shotTypeOffenseSlot(handler)-1]
	def := shotTypeWeights[defender.slot-1]
	adj := func(rating, offW, defW int) float64 {
		v := rating - offW + defW
		if v < 1 {
			v = 1
		}
		return float64(v)
	}
	oo = adj(handler.OO, off[0], def[0])
	do = adj(handler.DriveOff, off[1], def[1])
	po = adj(handler.PO, off[2], def[2])
	return
}

// selectShotType picks the offensive play type (outside / drive / post) by
// weighted random over the adjusted ODPT weights. It makes two randInt draws
// bounded by the weight sum. The first is a re-pick whose result the second
// always overwrites, so only its draw reaches later play. The second draw d
// picks post when d > oo+do, drive when d > oo, and outside otherwise.
func selectShotType(handler, defender onCourt, r *rng.RNG) playType {
	w1, w2, w3 := shotPickWeights(handler, defender)
	_ = randInt(r, w1+w2+w3) // re-pick draw; the pick below overwrites its result
	return shotTypePick(w1, w2, w3, r)
}

// shotPickWeights is adjustedShotWeights as integers, the form the draws use.
// Each is at least 1.
func shotPickWeights(handler, defender onCourt) (w1, w2, w3 int) {
	oo, do, po := adjustedShotWeights(handler, defender)
	return int(oo), int(do), int(po)
}

// shotTypePick is selectShotType's second draw on its own.
func shotTypePick(w1, w2, w3 int, r *rng.RNG) playType {
	switch d := randInt(r, w1+w2+w3); {
	case d > w1+w2:
		return playPost
	case d > w1:
		return playDrive
	default:
		return playOutside
	}
}
