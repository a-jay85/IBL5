package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// The prior-handler path's constants, as the reference gives them.
const (
	priorCapScale       = 3.0  // the limit's cap, times the four rate terms
	priorType5CapScale  = 4.0  // the same for play type 5, times Type5Cap
	priorLimitCost      = 2.0  // what one call takes off Limit
	priorLimitFloor     = 0.5  // Limit's floor, times the four rate terms
	priorType5Cost      = 1.0  // what one play type 5 call takes off Type5Limit
	priorType5Floor     = 1.0  // Type5Limit's floor
	staffFocusNeutral   = 3.0  // the staff focus value that changes nothing
	staffFocusStep      = 0.01 // one step of staff focus
	staffFocusLimitGain = 10.0 // how hard a focus step moves the limit
)

// priorHandlerState is what the prior-handler path reads: the player's running
// limits, his rate terms, his team's staff focus and three one-shot flags.
type priorHandlerState struct {
	// Slot is the lineup slot the caller already holds for the prior handler.
	Slot int
	// Limit is record field +0xd98, what the keep roll must not exceed. Each
	// call takes 2 off it. JSB starts it at 3 times the sum of Terms (91104).
	Limit float64
	// Type5Limit and Type5Cap are +0xda0 and +0xda8, the play type 5 forms.
	Type5Limit float64
	Type5Cap   float64
	// Terms are the rate terms +0xde0, +0xd78, +0xdb0 and +0xd90.
	Terms [4]float64
	// StaffFocus holds the offensive staff's +0x120, +0x124 and +0x128, for
	// play types 1, 2 and 3. 3 is neutral.
	StaffFocus [3]int
	// OneShot holds the engine flags +0x6316, +0x6318 and +0x6317, in the order
	// JSB tests them. They scale the limit by 3, 2 and 3. Only the first one
	// set is used, and using it clears it.
	OneShot [3]bool
}

// priorHandlerRoll ports the prior-handler path of the ball-handler pick
// (decompile 96966-97054). It reports whether the prior handler keeps the ball,
// and returns in.Prior with the call's costs taken off.
//
// Play type 6 draws a rand_int(3) to choose the staff focus value. Play types 1,
// 2 and 3 name theirs and draw nothing, and any other type uses none. Then one
// uniform draw on [0, total) from FUN_005c6100 keeps the ball with him when it
// lands at or under the limit. total is the sum of the handling weights.
func priorHandlerRoll(in ballHandlerInputs, total float64, r *rng.RNG) (bool, priorHandlerState) {
	p := in.Prior
	sum := p.Terms[0] + p.Terms[1] + p.Terms[2] + p.Terms[3]
	limit, limitCap := p.Limit, float64(sum*priorCapScale)
	if in.PlayType == 5 {
		limit, limitCap = p.Type5Limit, float64(p.Type5Cap*priorType5CapScale)
		p.Type5Limit = max(p.Type5Limit-priorType5Cost, priorType5Floor)
	}

	for i, scale := range [3]float64{3, 2, 3} {
		if p.OneShot[i] {
			limit = float64(limit * scale)
			p.OneShot[i] = false
			break
		}
	}

	focus := in.PlayType
	if in.PlayType == 6 {
		focus = randInt(r, 3)
	}
	var term float64
	if focus >= 1 && focus <= 3 {
		term = float64((float64(p.StaffFocus[focus-1]) - staffFocusNeutral) * staffFocusStep)
	}
	limit = min(float64((float64(term*staffFocusLimitGain)+1.0)*limit), limitCap)

	u := float64(float64(r.Raw()) / float64(rng.RawMax+1) * total)
	// JSB sums the floor's terms in another order than the cap's.
	floor := float64((p.Terms[0] + p.Terms[2] + p.Terms[3] + p.Terms[1]) * priorLimitFloor)
	p.Limit = max(p.Limit-priorLimitCost, floor)
	return u <= limit, p
}
