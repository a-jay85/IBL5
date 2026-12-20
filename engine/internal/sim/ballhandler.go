package sim

import (
	"math"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// ballHandlerRating returns the ODPT rating that drives ball-handling
// probability for a given lineup slot (00_MASTER_REFERENCE.md "Ball Handler
// Selection"): slot 1 (PG) → drive offense, slots 2-3 (SG/SF) → outside
// offense, slots 4-5 (PF/C) → post offense. Floored at 1 so an all-zero roster
// still yields a valid, divide-by-zero-free distribution.
func ballHandlerRating(p onCourt) int {
	var r int
	switch p.slot {
	case slotPG:
		r = p.DriveOff
	case slotSG, slotSF:
		r = p.OO
	case slotPF, slotC:
		r = p.PO
	default:
		r = p.OO
	}
	if r < 1 {
		r = 1
	}
	return r
}

// ballHandlerShare is the JSB exponential-concentration share
// rating / (team_total_for_that_rating − rating). The denominator is guarded so
// a sole or dominant handler (team_total == rating) cannot divide by zero.
func ballHandlerShare(rating, teamTotal int) float64 {
	denom := teamTotal - rating
	if denom <= 0 {
		denom = 1
	}
	return float64(rating) / float64(denom)
}

// selectBallHandler picks which starter initiates the possession by weighted
// random over each starter's ball-handling share. The team total is summed per
// rating type (OO/DO/PO) exactly as the decompile does, so each starter's share
// uses the correct denominator for its slot.
// Its one draw comes from FUN_005c6100 and reads r.Raw(), so a replay logs
// api "raw", the form the JSB draw log matches.
func selectBallHandler(t *teamState, r *rng.RNG) onCourt {
	var totOO, totDO, totPO int
	for _, p := range t.players {
		oo, do, po := p.OO, p.DriveOff, p.PO
		if oo < 1 {
			oo = 1
		}
		if do < 1 {
			do = 1
		}
		if po < 1 {
			po = 1
		}
		totOO += oo
		totDO += do
		totPO += po
	}

	shares := make([]float64, len(t.players))
	var sum float64
	for i, p := range t.players {
		rating := ballHandlerRating(p)
		var total int
		switch p.slot {
		case slotPG:
			total = totDO
		case slotSG, slotSF:
			total = totOO
		case slotPF, slotC:
			total = totPO
		default:
			total = totOO
		}
		shares[i] = ballHandlerShare(rating, total)
		sum += shares[i]
	}

	if sum <= 0 || len(t.players) == 0 {
		return t.players[0]
	}
	roll := float64(r.Raw()) / float64(rng.RawMax+1) * sum
	var acc float64
	for i, s := range shares {
		acc += s
		if roll <= acc {
			return t.players[i]
		}
	}
	return t.players[len(t.players)-1]
}

// ballHandlerFlagCount is the length of the per-slot usage-dominance flag table
// the ported selector writes. Index 0 is unused. Indexes 1-5 hold offensive team
// 2's slots 1-5, and indexes 6-10 hold team 1's slots 1-5.
const ballHandlerFlagCount = 11

// The ported selector's constants, as the reference gives them.
const (
	// ballHandlerFlagGate is the share of the lineup's two-point composite a
	// player must clear before the routine rolls that player's flag.
	ballHandlerFlagGate = 0.3
	// ballHandlerFlagRollScale scales the flag roll: the flag is set when a
	// uniform draw on [0, 0.5) lands below the player's share.
	ballHandlerFlagRollScale = 0.5
	// ballHandlerFlagValue is the value a set flag holds.
	ballHandlerFlagValue = 4
	// ballHandlerShareCap caps a dominant player's composite at this share of
	// the lineup's sum before it enters the handling weight.
	ballHandlerShareCap = 0.375
	// ballHandlerRatingScale multiplies the slot rating in the share's divisor.
	ballHandlerRatingScale = 0.05
)

// ballHandlerPlayer holds what the ported selector reads for one on-court
// player, in lineup-slot order.
type ballHandlerPlayer struct {
	// ID is the player's league index. The routine returns it for the pick.
	ID int
	// OutsideOff, DriveOff and PostOff are the OO, DO and PO ratings. Slot 1
	// uses DO, slots 2-3 use OO and slots 4-5 use PO, as ballHandlerRating does.
	OutsideOff int
	DriveOff   int
	PostOff    int
	// TwoPtComposite is the per-game two-point composite that
	// twoPtBucketWeight models. It drives the usage-dominance flag.
	TwoPtComposite float64
	// Aux1 scales the share term of the handling multiplier. The reference
	// calls it only a per-call scalar.
	Aux1 int
	// Aux2 is a base term of the handling weight that the home-court term
	// shifts up for team 2. The reference gives it no meaning.
	Aux2 float64
	// Aux3 is added to the player's cumulative weight after the multiplier,
	// and it is the numerator of the p8 branch. The reference gives it no
	// meaning.
	Aux3 float64
	// Aux4 is a base term of the handling weight that the home-court term
	// shifts the other way from Aux2. The reference gives it no meaning.
	Aux4 float64
}

// ballHandlerInputs holds every value the ported ball-handler selector reads.
// gameState.ballHandlerInputs fills it in a simulated game; the pl-0010 trace
// test fills it from the capture.
type ballHandlerInputs struct {
	Players [5]ballHandlerPlayer
	// OffTeam is the offensive team, 1 or 2. It sets the sign of the
	// home-court term and which half of the flag table the routine writes.
	OffTeam int
	// HomeCourt is 1 when the home-court term applies.
	HomeCourt int
	// HomeCourtAdv is the home-court advantage the term scales.
	HomeCourtAdv float64
	// PosTwoPtPct is the league per-position 2P% table (x100), slot 1 first.
	PosTwoPtPct [5]float64
	// WeightGate is the config gate for the handling multiplier. At 0 every
	// multiplier is 1.0.
	WeightGate int
	// PlayType is the caller's play code. Play type 5 rolls p8 first.
	PlayType int
	// PrevHandler is the player who already holds the ball, or 0. Headless JSB
	// always passes 0 (see the game-start comment in simGame); a non-zero value
	// needs UI code to set +0x63a8.
	PrevHandler int
	// Prior holds what the prior-handler path reads. It is read only when
	// PrevHandler is above 0, so a simulated game leaves it empty.
	Prior priorHandlerState
	// P8In is the caller's p8 byte before the call.
	P8In int
	// TeamRollTerms are the four team terms whose sum scales the play-type-5
	// p8 roll. TeamRollLimit is the value the roll must not exceed. The
	// reference gives them no meaning.
	TeamRollTerms [4]float64
	TeamRollLimit float64
	// FlagsBefore is the flag table before the call. The routine rewrites
	// only the slots whose share clears ballHandlerFlagGate.
	FlagsBefore [ballHandlerFlagCount]int
}

// ballHandlerResult holds the ported selector's outputs: the picked player's
// league index, the picked slot, the two caller bytes and the flag table.
type ballHandlerResult struct {
	Ret   int
	Slot  int
	P6    int
	P8    int
	Flags [ballHandlerFlagCount]int
	// PlayCalled is true when the prior-handler path let the prior handler keep
	// the ball. JSB sets and clears it at decompile 97035 and 97042.
	PlayCalled bool
	// Prior is in.Prior after the call: the limits are spent and the one-shot
	// flag that was used is cleared.
	Prior priorHandlerState
}

// selectBallHandlerJSB is the faithful JSB ball-handler selector, ported with
// every read as an explicit input. Its draws come from FUN_005c6100 and read
// r.Raw(), so a replay logs api "raw", the form the JSB draw log matches.
// gameState.pickBallHandler calls it at game start and at every half-court
// possession.
//
// The draws run in the reference's order. Play type 5 with no prior handler
// rolls p8 first. Each slot whose two-point share clears 0.3 rolls its flag. A
// prior handler then runs priorHandlerRoll (decompile 96966-97054), which can
// keep the ball with him. Last, a roll over the cumulative handling weights
// picks the slot, rolling again when the draw lands on no slot. JSB takes that
// last roll even when the prior handler kept the ball, and drops its result.
// Headless JSB never passes a prior handler: no pl-0010 record holds one
// (TestPl0010CapturesHoldNoPriorHandler, a-jay85/IBL5-backlog#2005).
// The caller must pass weights ballHandlerWeightsUsable accepts, or the pick
// loop never ends.
func selectBallHandlerJSB(in ballHandlerInputs, r *rng.RNG) ballHandlerResult {
	p8 := in.P8In
	if in.PlayType == 5 && in.PrevHandler == 0 {
		// The capture holds no play type 5 record, so no test pins this roll.
		scale := in.TeamRollTerms[0] + in.TeamRollTerms[1] + in.TeamRollTerms[2] + in.TeamRollTerms[3]
		u := float64(r.Raw()) / float64(rng.RawMax+1) * scale
		p8 = 0
		if u <= in.TeamRollLimit {
			p8 = 1
		}
	}
	flags := usageDominanceFlagsFor(in, r)
	cum := ballHandlerWeights(in, p8)

	ret, slot := 0, 0
	prior, kept, barred := in.Prior, false, 0
	if in.PrevHandler > 0 {
		kept, prior = priorHandlerRoll(in, cum[5], r)
		switch {
		case kept:
			ret, slot = in.PrevHandler, in.Prior.Slot
		case in.PlayType != 5:
			barred = in.PrevHandler
		}
	}

	for first := true; first || ret == 0; first = false {
		u := float64(float64(r.Raw()) / float64(rng.RawMax+1) * cum[5])
		for k := 1; k <= 5; k++ {
			if u <= cum[k] && cum[k-1] < u && ret == 0 && in.Players[k-1].ID != 0 && in.Players[k-1].ID != barred {
				slot = k
				ret = in.Players[k-1].ID
			}
		}
	}
	// With no prior handler the routine never writes p6, and every captured
	// caller passes 0.
	p6 := 0
	if kept {
		p6 = 1
	}

	return ballHandlerResult{
		Ret:        ret,
		Slot:       slot,
		P6:         p6,
		P8:         p8,
		Flags:      flags,
		PlayCalled: kept,
		Prior:      prior,
	}
}

// ballHandlerWeightsUsable reports whether the pick loop in selectBallHandlerJSB
// can end for these inputs: every cumulative weight is finite, the total is
// positive, and some slot with a player has a weight band a draw can land in.
// It draws nothing. Off play type 5 the routine leaves p8 at in.P8In, so a
// caller off play type 5 checks the weights the pick will use. A prior handler
// who loses the ball off play type 5 cannot be picked again, so he does not
// count, and a prior handler who can keep it needs a lineup slot of his own.
func ballHandlerWeightsUsable(in ballHandlerInputs) bool {
	cum := ballHandlerWeights(in, in.P8In)
	for _, c := range cum {
		if math.IsNaN(c) || math.IsInf(c, 0) {
			return false
		}
	}
	if !(cum[5] > 0) {
		return false
	}
	barred := 0
	if in.PrevHandler > 0 {
		if in.Prior.Slot < 1 || in.Prior.Slot > 5 || in.Players[in.Prior.Slot-1].ID != in.PrevHandler {
			return false
		}
		if in.PlayType != 5 {
			barred = in.PrevHandler
		}
	}
	for k := 1; k <= 5; k++ {
		if id := in.Players[k-1].ID; id != 0 && id != barred && cum[k] > cum[k-1] {
			return true
		}
	}
	return false
}

// ballHandlerWeights returns the cumulative handling weights the pick roll
// lands in: cum[k] is the running total through slot k, and cum[0] is 0.
func ballHandlerWeights(in ballHandlerInputs, p8 int) [6]float64 {
	var sum float64
	var totOO, totDO, totPO int
	for _, p := range in.Players {
		sum += p.TwoPtComposite
		totOO += p.OutsideOff
		totDO += p.DriveOff
		totPO += p.PostOff
	}

	// Products are wrapped in float64() so the compiler cannot fuse them into
	// a later add; the reference rounds every step to a double.
	var cum [6]float64
	for k := 1; k <= 5; k++ {
		p := in.Players[k-1]
		var rating, total int
		switch k {
		case slotPG:
			rating, total = p.DriveOff, totDO
		case slotSG, slotSF:
			rating, total = p.OutsideOff, totOO
		default:
			rating, total = p.PostOff, totPO
		}
		rf := float64(rating)
		share := rf / (float64(total) - rf)
		mult := float64((share/float64(rf*ballHandlerRatingScale)*float64(p.Aux1)/in.PosTwoPtPct[k-1] + 1.0) * 0.5)
		if in.WeightGate == 0 {
			mult = 1.0
		}

		composite := p.TwoPtComposite
		if p.TwoPtComposite/sum > ballHandlerShareCap {
			composite = float64(sum * ballHandlerShareCap)
		}
		aux2, aux4 := p.Aux2, p.Aux4
		if in.HomeCourt == 1 {
			shift := float64(float64(in.OffTeam*2-3) * in.HomeCourtAdv)
			aux2 = shift + aux2
			aux4 = aux4 - shift
		}
		var w float64
		if p8 == 1 {
			w = float64(p.Aux3 / composite * aux4)
		} else {
			w = float64((composite + aux4 + aux2) * mult)
		}
		cum[k] = w + cum[k-1] + p.Aux3
	}
	return cum
}

// usageDominanceFlagsFor rolls the per-slot usage-dominance flags the ported
// selector writes. A slot whose share of the lineup's two-point composite clears
// ballHandlerFlagGate draws once from FUN_005c6100: its flag is set when a
// uniform draw on [0, 0.5) lands below the share, and cleared otherwise. A share
// above 0.5 always sets it. Slots under the gate keep their FlagsBefore value.
//
// It does not reuse computeUsageDominanceFlags. That function sets the flag
// only when the share exceeds 0.5 and draws nothing, so it cannot match a
// capture in which the routine draws for each share over 0.3. The game keeps
// the table in gameState.usageFlags, and the half-court usage-dominance shift
// (gameState.usageAdjustFor) reads it.
func usageDominanceFlagsFor(in ballHandlerInputs, r *rng.RNG) [ballHandlerFlagCount]int {
	flags := in.FlagsBefore
	var sum float64
	for _, p := range in.Players {
		sum += p.TwoPtComposite
	}
	for k := 1; k <= 5; k++ {
		share := in.Players[k-1].TwoPtComposite / sum
		if !(share > ballHandlerFlagGate) {
			continue
		}
		idx := k
		if in.OffTeam == 1 {
			idx = k + 5
		}
		u := float64(r.Raw()) / float64(rng.RawMax+1) * ballHandlerFlagRollScale
		flags[idx] = 0
		if u < share {
			flags[idx] = ballHandlerFlagValue
		}
	}
	return flags
}

// The play codes a simulated game passes the ball-handler pick. Headless JSB
// passes 6 at game start and 1 at each half-court possession; only UI code
// sets another value. The routine branches on play type only for 5, so both
// callers take the same path and never read TeamRollTerms or TeamRollLimit.
const (
	ballHandlerPlayGameStart  = 6
	ballHandlerPlayPossession = 1
)

// ballHandlerWeightGate is the handling-multiplier gate a simulated game
// passes. Every pl-0010 capture record holds 1, and with 0 the port mispicks
// some of those records (TestTracePinnedPl0010WeightGateIsLive).
const ballHandlerWeightGate = 1

// ballHandlerInputs builds the ball-handler pick's inputs for the offense t.
// Players sit at their lineup slot; a slot no on-court player holds keeps ID 0,
// which the pick loop skips. lineup returns the on-court player at each slot.
// The player terms come from the engine's per-game composites: TwoPtComposite
// from twoPtBucketWeight, Aux1 from FGP, Aux2 from d78Composite, Aux3 from
// threePtBucketWeight and Aux4 from tovRate. OffTeam is 2 for the home team.
// The home-court term applies whenever the engine's home-court guard is on, and
// its size is 0 in an All-Star game, as hcaDelta does. Every call passes no
// prior handler and p8 0 (see the game-start comment in simGameWith).
func (gs *gameState) ballHandlerInputs(t *teamState, playType int) (in ballHandlerInputs, lineup [5]*onCourt) {
	for i := range t.players {
		p := &t.players[i]
		if p.slot < 1 || p.slot > 5 || lineup[p.slot-1] != nil {
			continue
		}
		lineup[p.slot-1] = p
		in.Players[p.slot-1] = ballHandlerPlayer{
			ID:             p.PID,
			OutsideOff:     p.OO,
			DriveOff:       p.DriveOff,
			PostOff:        p.PO,
			TwoPtComposite: twoPtBucketWeight(*p),
			Aux1:           p.FGP,
			Aux2:           d78Composite(*p),
			Aux3:           threePtBucketWeight(*p),
			Aux4:           tovRate(*p),
		}
	}
	in.OffTeam = 1
	if t.isHome {
		in.OffTeam = 2
	}
	ei := newEngineInit()
	if ei.hcaGuard {
		in.HomeCourt = 1
	}
	if !isASG(gs.gameType) {
		in.HomeCourtAdv = ei.hcaMagnitude
	}
	copy(in.PosTwoPtPct[:], gs.posTwoPtPct[1:])
	in.WeightGate = ballHandlerWeightGate
	in.PlayType = playType
	in.FlagsBefore = gs.usageFlags
	return in, lineup
}

// pickBallHandler picks the offense's ball handler with selectBallHandlerJSB
// and carries the usage-dominance flags forward in gs.usageFlags.
//
// Two degrades keep the pick loop finite. When the weights are not usable with
// the multiplier on (a zero position 2P% entry from an unwired bundle, or a
// zero rating with the gate on, gives 0/0 or x/0), the pick runs with the gate
// off, so every multiplier is 1.0. When they are still not usable (no lineup
// player holds an ID, or the weights sum to nothing), selectBallHandler picks
// instead. It reads one raw draw, the same count the JSB pick takes when no
// flag rolls and the first pick roll lands. A bundle from backup.ToBundle takes
// the first path.
//
// The second value is the play the pick leaves for the possession's shot-type
// picks.
func (gs *gameState) pickBallHandler(t *teamState, playType int) (onCourt, playCall) {
	in, lineup := gs.ballHandlerInputs(t, playType)
	if !ballHandlerWeightsUsable(in) {
		in.WeightGate = 0
	}
	if !ballHandlerWeightsUsable(in) {
		return selectBallHandler(t, gs.rng), playCall{playType: playType}
	}
	res := selectBallHandlerJSB(in, gs.rng)
	gs.usageFlags = res.Flags
	if gs.ballHandlerTrace != nil {
		gs.ballHandlerTrace(in, res)
	}
	return *lineup[res.Slot-1], playCall{playType: playType, prior: in.PrevHandler > 0, called: res.PlayCalled}
}
